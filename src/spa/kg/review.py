"""Curation flow: the agent proposes knowledge graph changes; a person approves them.

The agent never edits live nodes mid-analysis. It writes the complete proposed node to
`knowledge_graph/_staged/<folder>/<id>.md`, with one extra frontmatter block:

    staging:
      change_type: new | update | deprecate
      target_node: <path relative to knowledge_graph/ where the node should live>
      evidence: <one line: what the proposal is based on>
      proposed: YYYY-MM-DD

The staging data sits under its own key so it can never collide with node fields such as a
finding's `status`. `approve` validates the draft against its target type, strips the block,
writes the node and removes the draft. `reject` moves it to `_staged/_rejected/` with a note.
"""

from __future__ import annotations

import datetime as dt
import difflib
import errno
import os
import re
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import yaml

from spa.kg.loader import Graph, Node, load_graph, parse_markdown
from spa.kg.taxonomy import type_for_path
from spa.kg.validate import Issue, check_node, table_field_errors
from spa.paths import KG_ROOT, REPO_ROOT

STAGING_KEY = "staging"
STAGING_FIELDS = ("change_type", "target_node", "evidence", "proposed")
CHANGE_TYPES = {"new", "update", "deprecate"}


@dataclass
class Draft:
    path: Path
    meta: dict
    body: str

    @property
    def id(self) -> str:
        return str(self.meta.get("id") or self.path.stem)

    @property
    def staging(self) -> dict:
        value = self.meta.get(STAGING_KEY)
        return value if isinstance(value, dict) else {}

    @property
    def target(self) -> str:
        return str(self.staging.get("target_node", ""))

    @property
    def change_type(self) -> str:
        return str(self.staging.get("change_type", ""))

    def node_meta(self) -> dict:
        meta = {k: v for k, v in self.meta.items() if k != STAGING_KEY}
        if self.change_type == "deprecate":
            if meta.get("type") == "finding":
                meta["status"] = "superseded"
            else:
                meta["deprecated"] = True
        return meta


def _inside_graph(target: str) -> bool:
    """A relative `.md` path inside the graph, outside `_staged/`, `_templates/` and the like."""
    text = str(target)
    p = PurePosixPath(text)
    return (
        bool(text)
        and "\\" not in text
        and not p.is_absolute()
        and ".." not in p.parts
        and p.suffix == ".md"
        and not any(part.startswith("_") for part in p.parts)
    )


def _safe_target_path(root: Path, target: str) -> Path | None:
    """Resolve a lexical KG target only when no path component redirects via a symlink."""
    if not _inside_graph(target):
        return None
    graph_root = Path(root).resolve()
    candidate = graph_root.joinpath(*PurePosixPath(target).parts)
    try:
        resolved = candidate.resolve(strict=False)
        resolved.relative_to(graph_root)
    except (OSError, RuntimeError, ValueError):
        return None
    return candidate if resolved == candidate else None


def _todo_fields(meta: object, prefix: str = "") -> list[str]:
    if isinstance(meta, dict):
        return [f for k, v in meta.items() for f in _todo_fields(v, f"{prefix}{k}.")]
    if isinstance(meta, list):
        return [f for i, v in enumerate(meta) for f in _todo_fields(v, f"{prefix}{i}.")]
    return [prefix.rstrip(".")] if isinstance(meta, str) and "TODO" in meta else []


def staged_dir(root: Path | None = None) -> Path:
    return Path(root or KG_ROOT) / "_staged"


def _is_path_redirect_error(error: OSError) -> bool:
    return error.errno in {
        errno.ELOOP,
        errno.ENOTDIR,
        getattr(errno, "ENOTSUP", errno.EINVAL),
    }


def _open_root_fd(root: Path, *, create: bool = False) -> int:
    """Open the resolved KG root by walking from `/`, refusing symlinks at each step."""
    dir_fd_operations = {os.open, os.mkdir, os.unlink, os.stat}
    if not hasattr(os, "O_NOFOLLOW") or not dir_fd_operations.issubset(os.supports_dir_fd):
        raise OSError(errno.ENOTSUP, "descriptor-anchored KG operations are unavailable")
    resolved_root = Path(root).resolve()
    if create:
        resolved_root.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in resolved_root.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _open_dir_at(root: Path, parts: tuple[str, ...], *, create: bool = False) -> int:
    """Open a directory beneath the resolved KG root without following path symlinks."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = _open_root_fd(root, create=create)
    try:
        for part in parts:
            if part in {"", ".", ".."} or "/" in part or "\\" in part:
                raise ValueError("invalid relative directory path")
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _open_relative_file(root: Path, relative: Path, flags: int, *, mode: int = 0o666) -> int:
    """Open the final component relative to an anchored, no-follow parent directory."""
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError("invalid relative file path")
    parent_fd = _open_dir_at(root, relative.parts[:-1])
    try:
        return os.open(
            relative.parts[-1],
            flags | getattr(os, "O_NOFOLLOW", 0),
            mode,
            dir_fd=parent_fd,
        )
    finally:
        os.close(parent_fd)


def _read_relative_file(root: Path, relative: Path) -> str:
    fd = _open_relative_file(root, relative, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(errno.EINVAL, "KG review files must be regular files")
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        return stream.read()


def _write_relative_file(root: Path, relative: Path, text: str, *, exclusive: bool = False) -> None:
    parent_fd = _open_dir_at(root, relative.parts[:-1], create=True)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
    flags |= getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(
            relative.parts[-1],
            flags | getattr(os, "O_NOFOLLOW", 0),
            0o666,
            dir_fd=parent_fd,
        )
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(errno.EINVAL, "KG review files must be regular files")
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                fd = -1
                stream.write(text)
        finally:
            if fd >= 0:
                os.close(fd)
    finally:
        os.close(parent_fd)


def _replace_relative_file(
    root: Path, relative: Path, text: str, *, exclusive: bool = False
) -> None:
    """Atomically install or replace a KG node without exposing partial content."""
    parent_fd = _open_dir_at(root, relative.parts[:-1], create=True)
    name = relative.parts[-1]
    temporary = f".{name}.{secrets.token_hex(8)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(temporary, flags, 0o666, dir_fd=parent_fd)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                fd = -1
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            if fd >= 0:
                os.close(fd)
        if exclusive:
            os.link(
                temporary,
                name,
                src_dir_fd=parent_fd,
                dst_dir_fd=parent_fd,
                follow_symlinks=False,
            )
            os.unlink(temporary, dir_fd=parent_fd)
        else:
            os.rename(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        os.fsync(parent_fd)
    except BaseException:
        try:
            os.unlink(temporary, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
        raise
    finally:
        os.close(parent_fd)


def _unlink_relative_file(root: Path, relative: Path) -> None:
    parent_fd = _open_dir_at(root, relative.parts[:-1])
    try:
        os.unlink(relative.parts[-1], dir_fd=parent_fd)
    finally:
        os.close(parent_fd)


def _staged_relative(path: Path, root: Path) -> Path:
    return path.relative_to(staged_dir(root))


def list_drafts(root: Path | None = None) -> list[Draft]:
    root = Path(root or KG_ROOT)
    base = staged_dir(root)
    drafts = []
    try:
        staged_fd = _open_dir_at(root, ("_staged",))
    except FileNotFoundError:
        return []
    except OSError as e:
        if _is_path_redirect_error(e):
            raise ValueError("staged directory must not resolve through a symlink") from e
        raise

    def visit(directory_fd: int, relative_dir: Path) -> None:
        with os.scandir(directory_fd) as entries:
            names = sorted(entry.name for entry in entries)
        for name in names:
            relative = relative_dir / name
            try:
                entry_stat = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(entry_stat.st_mode):
                if name.endswith(".md") and "_rejected" not in relative.parts:
                    raise ValueError("staged draft must not resolve through a symlink")
                continue
            try:
                child_fd = os.open(
                    name,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=directory_fd,
                )
            except OSError as e:
                if e.errno not in {errno.ENOTDIR, errno.ELOOP, errno.ENOENT}:
                    raise
                if not name.endswith(".md"):
                    if e.errno == errno.ELOOP:
                        raise ValueError(
                            "staged draft directory must not resolve through a symlink"
                        ) from e
                    continue
                if "_rejected" in relative.parts or name.startswith("_"):
                    continue
                try:
                    file_fd = _open_relative_file(
                        root,
                        Path("_staged") / relative,
                        os.O_RDONLY | getattr(os, "O_NONBLOCK", 0),
                    )
                except OSError as file_error:
                    if _is_path_redirect_error(file_error):
                        raise ValueError(
                            "staged draft must not resolve through a symlink"
                        ) from file_error
                    raise
                if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                    os.close(file_fd)
                    raise ValueError("staged draft must be a regular file") from None
                with os.fdopen(file_fd, "r", encoding="utf-8") as draft_file:
                    meta, body = parse_markdown(draft_file.read())
                drafts.append(Draft(base / relative, meta, body))
            else:
                try:
                    visit(child_fd, relative)
                finally:
                    os.close(child_fd)

    try:
        visit(staged_fd, Path())
    finally:
        os.close(staged_fd)
    drafts.sort(key=lambda draft: draft.path.as_posix())
    return drafts


def find_draft(node_id: str, root: Path | None = None) -> Draft:
    for d in list_drafts(root):
        if d.id == node_id:
            return d
    raise KeyError(f"No staged draft with id {node_id!r}")


def render(meta: dict, body: str) -> str:
    fm = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
    body = body.lstrip("\n")
    return f"---\n{fm}\n---\n\n{body}"


def diff(node_id: str, root: Path | None = None) -> str:
    root = Path(root or KG_ROOT)
    d = find_draft(node_id, root)
    target = _safe_target_path(root, d.target)
    if target is None:
        raise ValueError("Draft target resolves through a symlink or outside the knowledge graph")
    try:
        live = _read_relative_file(root, Path(d.target))
    except FileNotFoundError:
        live = ""
    except OSError as e:
        if _is_path_redirect_error(e) or e.errno == errno.EINVAL:
            raise ValueError(
                "Draft target resolves through a symlink or outside the knowledge graph"
            ) from e
        raise
    return "".join(
        difflib.unified_diff(
            live.splitlines(keepends=True),
            render(d.node_meta(), d.body).splitlines(keepends=True),
            fromfile=f"live/{d.target}",
            tofile=f"staged/{d.id}",
        )
    )


def impact(node_id: str, root: Path | None = None) -> dict:
    """Return a read-only, deterministic dependency report for a staged KG change.

    This reports declared graph links and explicit text mentions in evaluation prompts. It does
    not infer SQL semantics, run queries, or predict whether result values will change.
    """
    from spa.kg.validate import REF_FIELDS

    root = Path(root or KG_ROOT)
    draft = find_draft(node_id, root)
    graph = load_graph(root)
    target = draft.target
    if _safe_target_path(root, target) is None:
        raise ValueError("Draft target resolves through a symlink or outside the knowledge graph")
    existing = graph.nodes.get(draft.id)
    if draft.change_type == "new":
        changed = None
    elif existing is not None:
        changed = existing
    else:
        changed = None

    def refs(node: Node) -> list[tuple[str, str]]:
        found = []
        for field in REF_FIELDS:
            values = node.meta.get(field, [])
            if isinstance(values, str):
                values = [values]
            if isinstance(values, list):
                found.extend((field, str(value)) for value in values)
        table = node.meta.get("table")
        if table:
            found.append(("table", str(table)))
        return found

    direct = []
    target_id = existing.id if existing else draft.id
    for node in graph.nodes.values():
        if node.id == target_id:
            continue
        for field, ref in refs(node):
            if ref == target_id:
                direct.append({"node_id": node.id, "node_type": node.type, "field": field})
    direct.sort(key=lambda item: (item["node_id"], item["field"]))

    # Add validated table ownership links to the dependency graph.
    adjacency: dict[str, set[str]] = {key: set() for key in graph.nodes}
    for node in graph.nodes.values():
        for field, ref in refs(node):
            if ref in graph.nodes and ref != node.id and field != "queries_tables":
                adjacency[ref].add(node.id)
        table = node.meta.get("table")
        if table in graph.nodes and table != node.id:
            adjacency[str(table)].add(node.id)
    paths: dict[str, list[str]] = {}
    queue = [(target_id, [target_id])]
    while queue:
        current, path = queue.pop(0)
        for dependent in sorted(adjacency.get(current, ())):
            if dependent in path or dependent in paths:
                continue
            next_path = [*path, dependent]
            paths[dependent] = next_path
            queue.append((dependent, next_path))
    transitive = [
        {"node_id": key, "node_type": graph.nodes[key].type, "path": value}
        for key, value in sorted(paths.items())
        if key not in {item["node_id"] for item in direct}
    ]

    eval_mentions = []
    eval_root = REPO_ROOT / "eval"
    for name in ("golden.yaml", "resolver_golden.yaml"):
        path = eval_root / name
        if not path.is_file():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            eval_mentions.append({"file": name, "error": str(exc)})
            continue
        cases = data.get("prompts", []) if name == "golden.yaml" else data.get("questions", [])
        for case in cases if isinstance(cases, list) else []:
            serialized = yaml.safe_dump(case, sort_keys=True, allow_unicode=True)
            if re.search(rf"(?<![\w-]){re.escape(target_id)}(?![\w-])", serialized):
                eval_mentions.append(
                    {
                        "file": name,
                        "case_id": str(case.get("id", "unknown")),
                        "evidence": "exact identifier mention; not a declared dependency",
                    }
                )

    changed_fields = []
    body_changed = None
    if changed:
        proposed = draft.node_meta()
        changed_fields = sorted(
            key
            for key in set(changed.meta) | set(proposed)
            if changed.meta.get(key) != proposed.get(key)
        )
        body_changed = changed.body.strip() != draft.body.strip()
    return {
        "report_version": 1,
        "draft": {"id": draft.id, "change_type": draft.change_type, "target": target},
        "base_node": {"id": changed.id, "path": changed.path.relative_to(root).as_posix()}
        if changed
        else None,
        "changed_fields": changed_fields,
        "body_changed": body_changed,
        "declared_direct_dependents": direct,
        "declared_transitive_dependents": transitive,
        "evaluation_identifier_mentions": eval_mentions,
        "warnings": [
            "This report covers declared typed references only. Prose and external consumers may contain other dependencies.",
            "Evaluation identifier mentions are not proven semantic dependencies.",
            "No SQL, model, or data query was executed. Numeric result impact is unknown.",
            "A deprecation or update can change meaning even when declared links stay the same.",
        ],
    }


def check_draft(d: Draft, root: Path) -> list[Issue]:
    problems = []
    missing = [k for k in STAGING_FIELDS if k not in d.staging]
    if missing:
        problems.append(Issue(d.path, f"missing staging fields: {', '.join(missing)}", "error"))
    if d.change_type not in CHANGE_TYPES:
        problems.append(
            Issue(d.path, f"change_type must be one of {sorted(CHANGE_TYPES)}", "error")
        )
    target = d.target
    if not _inside_graph(target):
        problems.append(Issue(d.path, "target_node must be a relative path inside the KG", "error"))
        return problems
    target_path = _safe_target_path(root, target)
    if target_path is None:
        problems.append(Issue(d.path, "target_node must not resolve through a symlink", "error"))
        return problems
    exists = target_path.exists()
    if d.change_type == "new" and exists:
        problems.append(Issue(d.path, f"change_type is new but {target} already exists", "error"))
    if d.change_type in {"update", "deprecate"} and not exists:
        problems.append(Issue(d.path, f"{target} does not exist to {d.change_type}", "error"))
    node_type = type_for_path(target)
    if node_type is None:
        problems.append(Issue(d.path, f"{target} is not under a typed directory", "error"))
        return problems
    graph = load_graph(root)
    existing = graph.nodes.get(d.id)
    if d.change_type == "new" and existing is not None:
        problems.append(
            Issue(
                d.path,
                f"id `{d.id}` already exists at {existing.path.relative_to(root).as_posix()}",
                "error",
            )
        )
    if (
        d.change_type in {"update", "deprecate"}
        and existing is not None
        and existing.path.resolve() != (root / target).resolve()
    ):
        problems.append(
            Issue(
                d.path,
                f"`{d.id}` lives at {existing.path.relative_to(root).as_posix()}, not {target}",
                "error",
            )
        )
    todo = _todo_fields(d.node_meta())
    if todo or "TODO" in d.body:
        where = ", ".join(todo[:5]) + (" and the body" if "TODO" in d.body else "")
        problems.append(
            Issue(d.path, f"fill in the TODO placeholders first: {where.lstrip(', ')}", "error")
        )
    node = Node(d.id, node_type, target_path, d.node_meta(), d.body)
    scratch = Graph(root=root, nodes={**graph.nodes, d.id: node})
    problems += [
        Issue(d.path, i.message, "error")
        for i in check_node(node, scratch)
        if i.severity == "error"
    ]
    return problems


def approve(node_id: str, root: Path | None = None) -> Path:
    root = Path(root or KG_ROOT)
    d = find_draft(node_id, root)
    target = _safe_target_path(root, d.target)
    approved_text = render(d.node_meta(), d.body)

    # A prior attempt may have atomically installed the node and then stopped before
    # removing its draft. Treat that exact state as a completed approval on retry.
    if target is not None and target.exists():
        try:
            if _read_relative_file(root, Path(d.target)) == approved_text:
                _unlink_relative_file(root, Path("_staged") / _staged_relative(d.path, root))
                return target
        except FileNotFoundError:
            pass
        except OSError as e:
            if _is_path_redirect_error(e) or e.errno == errno.EINVAL:
                raise ValueError(
                    "Draft target resolves through a symlink or outside the knowledge graph"
                ) from e
            raise

    problems = check_draft(d, root)
    if problems:
        raise ValueError("Draft does not validate:\n" + "\n".join(str(p) for p in problems))
    if target is None:
        raise ValueError("Draft target resolves through a symlink or outside the knowledge graph")
    try:
        _replace_relative_file(
            root,
            Path(d.target),
            approved_text,
            exclusive=d.change_type == "new",
        )
    except OSError as e:
        if _is_path_redirect_error(e) or e.errno == errno.EINVAL:
            raise ValueError(
                "Draft target resolves through a symlink or outside the knowledge graph"
            ) from e
        raise
    _unlink_relative_file(root, Path("_staged") / _staged_relative(d.path, root))
    return target


def reject(node_id: str, note: str, root: Path | None = None) -> Path:
    root = Path(root or KG_ROOT)
    d = find_draft(node_id, root)
    draft_relative = _staged_relative(d.path, root)
    relative = Path("_staged") / "_rejected" / d.path.name
    n = 1
    meta = {**d.meta, "rejected": {"date": dt.date.today().isoformat(), "note": note}}
    while True:
        try:
            _replace_relative_file(root, relative, render(meta, d.body), exclusive=True)
            break
        except FileExistsError:
            n += 1
            relative = Path("_staged") / "_rejected" / f"{d.path.stem}.{n}.md"
        except OSError as e:
            if _is_path_redirect_error(e) or e.errno == errno.EINVAL:
                raise ValueError("rejected draft path must not resolve through a symlink") from e
            raise
    _unlink_relative_file(root, Path("_staged") / draft_relative)
    return root / relative


PENDING_HEADER = """# Pending knowledge graph changes

Generated by `spa kg review reindex` from `knowledge_graph/_staged/`. Read-only: edit the
drafts, not this file. Approve with `spa kg review --approve <id>`.
"""


def pending_index_path(root: Path | None = None) -> Path:
    return Path(root or KG_ROOT).parent / "KG_PENDING_COMMITS.md"


def _pending_table_cell(value: object) -> str:
    return " ".join(str(value).split()).replace("|", "\\|")


def render_pending_index(root: Path | None = None) -> str:
    root = Path(root or KG_ROOT)
    drafts = list_drafts(root)
    lines = [PENDING_HEADER, f"{len(drafts)} draft(s)."]
    if drafts:
        lines += [
            "",
            "| id | change | target | proposed | valid | evidence |",
            "|---|---|---|---|---|---|",
        ]
        for d in drafts:
            ok = "yes" if not check_draft(d, root) else "no"
            draft_id = _pending_table_cell(d.id).replace("`", "\\`")
            change_type = _pending_table_cell(d.change_type)
            target = _pending_table_cell(d.target)
            proposed = _pending_table_cell(d.staging.get("proposed", ""))
            ev = _pending_table_cell(d.staging.get("evidence", ""))
            lines.append(f"| `{draft_id}` | {change_type} | {target} | {proposed} | {ok} | {ev} |")
    return "\n".join(lines) + "\n"


def write_pending_index(root: Path | None = None) -> Path:
    path = pending_index_path(root)
    path.write_text(render_pending_index(root), encoding="utf-8")
    return path


def stage(
    meta: dict,
    body: str,
    target_node: str,
    change_type: str,
    evidence: str,
    root: Path | None = None,
) -> Path:
    """Write a draft. This is the only knowledge graph write the agent itself may make."""
    if change_type not in CHANGE_TYPES:
        raise ValueError(f"change_type must be one of {sorted(CHANGE_TYPES)}")
    if not _inside_graph(target_node):
        raise ValueError(
            f"target_node {target_node!r} must be a relative path inside the knowledge graph"
        )
    if not re.match(r"^[a-z0-9][a-z0-9_\-]*$", str(meta.get("id", ""))):
        raise ValueError(f"node id {meta.get('id')!r} is not a valid id")
    if type_for_path(target_node) in {"table", "metric"} and (bad := table_field_errors(meta)):
        raise ValueError("unsafe SQL fields: " + "; ".join(bad))
    root = Path(root or KG_ROOT)
    node_id = str(meta["id"])
    for draft in list_drafts(root):
        if draft.id == node_id:
            raise FileExistsError(f"Draft {node_id!r} is already staged at {draft.path}")
    full = {
        **{k: v for k, v in meta.items() if k != STAGING_KEY},
        STAGING_KEY: {
            "change_type": change_type,
            "target_node": target_node,
            "evidence": evidence,
            "proposed": dt.date.today().isoformat(),
        },
    }
    folder = Path(target_node).parent.name or "misc"
    relative = Path(folder) / f"{node_id}.md"
    path = staged_dir(root) / relative
    try:
        _replace_relative_file(
            root,
            Path("_staged") / relative,
            render(full, body.strip() + "\n"),
            exclusive=True,
        )
    except FileExistsError as e:
        raise FileExistsError(f"Draft path {path} already exists") from e
    except OSError as e:
        if _is_path_redirect_error(e) or e.errno == errno.EINVAL:
            raise ValueError("staged draft path must not resolve through a symlink") from e
        raise
    return path
