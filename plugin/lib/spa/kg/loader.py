"""Load the knowledge graph from markdown files into typed, cross-referenced nodes."""

from __future__ import annotations

import re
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


def parse_markdown(text: str) -> tuple[dict[str, Any], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise FrontmatterError("missing YAML frontmatter")
    try:
        meta = yaml.safe_load(m.group(1)) or {}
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
    return sorted(p for p in root.rglob("*.md") if is_node_path(p.relative_to(root).as_posix()))


def load_graph(root: Path | None = None) -> Graph:
    """Parse every node file. Unparseable files are recorded in `errors`, not raised."""
    root = Path(root or KG_ROOT)
    graph = Graph(root=root)
    for path in iter_node_files(root):
        rel = path.relative_to(root).as_posix()
        node_type = type_for_path(rel)
        try:
            meta, body = parse_markdown(path.read_text(encoding="utf-8"))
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
        graph.nodes[node_id] = Node(node_id, node_type, path, meta, body)
    return graph
