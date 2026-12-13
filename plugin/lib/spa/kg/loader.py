"""Load the knowledge graph from markdown files into typed, cross-referenced nodes."""

from __future__ import annotations

import errno
import os
import re
import stat
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from spa.kg.taxonomy import is_node_path, type_for_path
from spa.paths import KG_ROOT

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)


class FrontmatterError(ValueError):
    pass


def _construct_unique_mapping(
    loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[str, Any]:
    seen: list[Any] = []
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        seen.append(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


class _UniqueKeySafeLoader(yaml.SafeLoader):
    pass


_UniqueKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def parse_markdown(text: str) -> tuple[dict[str, Any], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise FrontmatterError("missing YAML frontmatter")
    try:
        meta = yaml.load(m.group(1), Loader=_UniqueKeySafeLoader) or {}
    except yaml.YAMLError as e:
        raise FrontmatterError(f"invalid YAML: {e}") from e
    if not isinstance(meta, dict):
        raise FrontmatterError("frontmatter is not a mapping")
    return meta, m.group(2)


@dataclass
class Node:
    id: str
    type: str
    path: Path
    meta: dict[str, Any]
    body: str
    raw_markdown: str | None = None

    @property
    def title(self) -> str:
        return str(self.meta.get("title", self.id))

    @property
    def related(self) -> list[str]:
        return [str(r) for r in self.meta.get("related") or []]

    def get(self, key: str, default: Any = None) -> Any:
        return self.meta.get(key, default)

    @property
    def deprecated(self) -> bool:
        """Set by an approved `deprecate` review; resolver and SQL builder skip such nodes."""
        return self.meta.get("deprecated") is True

    def sql_blocks(self) -> list[str]:
        return [b.strip() for b in re.findall(r"```sql\s*(.*?)```", self.body, re.S)]


@dataclass
class Graph:
    root: Path
    nodes: dict[str, Node] = field(default_factory=dict)
    errors: list[tuple[Path, str]] = field(default_factory=list)

    def of_type(self, node_type: str) -> list[Node]:
        return sorted((n for n in self.nodes.values() if n.type == node_type), key=lambda n: n.id)

    def get(self, node_id: str) -> Node | None:
        return self.nodes.get(node_id)

    def require(self, node_id: str, node_type: str | None = None) -> Node:
        node = self.nodes.get(node_id)
        if node is None or (node_type and node.type != node_type):
            kind = f" {node_type}" if node_type else ""
            raise KeyError(f"Unknown{kind} node: {node_id}")
        return node

    def neighbors(self, node_id: str) -> list[Node]:
        out = [self.nodes[r] for r in self.require(node_id).related if r in self.nodes]
        out += [n for n in self.nodes.values() if node_id in n.related and n not in out]
        return out

    def backlinks(self) -> dict[str, list[str]]:
        links: dict[str, list[str]] = defaultdict(list)
        for n in self.nodes.values():
            for r in n.related:
                links[r].append(n.id)
        return links


def iter_node_files(root: Path) -> list[Path]:
    files = []
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(directory)
        # os.walk does not recurse through symlinked directories when followlinks=False,
        # but prune them explicitly so traversal behavior is clear and stable.
        dirnames[:] = sorted(name for name in dirnames if not (current / name).is_symlink())
        for name in filenames:
            path = current / name
            if path.is_symlink() or not path.is_file():
                continue
            if is_node_path(path.relative_to(root).as_posix()):
                files.append(path)
    return sorted(files)


def _open_root_fd(root: Path) -> int:
    """Open a resolved graph root without following any path component."""
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise OSError(
            getattr(errno, "ENOTSUP", errno.EINVAL), "no-follow directory traversal is unavailable"
        )
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
    resolved = root.resolve(strict=True)
    current_fd = os.open("/", flags)
    try:
        for component in resolved.parts[1:]:
            next_fd = os.open(component, flags, dir_fd=current_fd)
            os.close(current_fd)
            current_fd = next_fd
        return current_fd
    except BaseException:
        os.close(current_fd)
        raise


def _read_node(root_fd: int, relative_path: Path) -> str:
    """Read a node through directory descriptors, refusing symlinks at every component."""
    if not relative_path.parts or ".." in relative_path.parts:
        raise ValueError("invalid relative node path")
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
    current_fd = os.dup(root_fd)
    try:
        for component in relative_path.parts[:-1]:
            next_fd = os.open(component, directory_flags, dir_fd=current_fd)
            os.close(current_fd)
            current_fd = next_fd
        file_fd = os.open(
            relative_path.name,
            os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
            dir_fd=current_fd,
        )
        if not stat.S_ISREG(os.fstat(file_fd).st_mode):
            os.close(file_fd)
            raise OSError(errno.EINVAL, "KG node must be a regular file")
        with os.fdopen(file_fd, "r", encoding="utf-8") as node_file:
            return node_file.read()
    finally:
        os.close(current_fd)


def load_graph(root: Path | None = None) -> Graph:
    """Parse every node file. Unparseable files are recorded in `errors`, not raised."""
    root = Path(root or KG_ROOT)
    graph = Graph(root=root)
    paths = iter_node_files(root)
    if not paths:
        return graph

    try:
        root_fd = _open_root_fd(root)
    except OSError as e:
        graph.errors.append((root, f"could not open graph root without following symlinks: {e}"))
        return graph

    try:
        for path in paths:
            rel_path = path.relative_to(root)
            rel = rel_path.as_posix()
            node_type = type_for_path(rel)
            try:
                raw_markdown = _read_node(root_fd, rel_path)
                meta, body = parse_markdown(raw_markdown)
            except OSError as e:
                graph.errors.append((path, f"could not open node without following symlinks: {e}"))
                continue
            except FrontmatterError as e:
                graph.errors.append((path, str(e)))
                continue
            node_id = str(meta.get("id") or path.stem)
            if node_type is None:
                graph.errors.append((path, "not under a typed directory"))
                continue
            if node_id in graph.nodes:
                graph.errors.append((path, f"duplicate id {node_id!r}"))
                continue
            graph.nodes[node_id] = Node(node_id, node_type, path, meta, body, raw_markdown)
    finally:
        os.close(root_fd)
    return graph
