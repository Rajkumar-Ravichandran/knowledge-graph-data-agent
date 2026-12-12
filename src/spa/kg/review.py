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
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import yaml

from spa.kg.loader import Graph, Node, load_graph, parse_markdown
from spa.kg.taxonomy import type_for_path
from spa.kg.validate import Issue, check_node, table_field_errors
from spa.paths import KG_ROOT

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


def _safe_staged_path(root: Path, relative: Path | str) -> Path | None:
    """Resolve a staged path only when it stays inside the KG without symlinks."""
    graph_root = Path(root).resolve()
    rel = PurePosixPath(relative.as_posix() if isinstance(relative, Path) else str(relative))
    if rel.is_absolute() or ".." in rel.parts or "\\" in str(relative):
        return None
    candidate = graph_root / "_staged" / Path(*rel.parts)
    try:
        resolved = candidate.resolve(strict=False)
        resolved.relative_to(graph_root)
    except (OSError, RuntimeError, ValueError):
        return None
    return candidate if resolved == candidate else None


def list_drafts(root: Path | None = None) -> list[Draft]:
    root = Path(root or KG_ROOT)
    base = _safe_staged_path(root, ".")
    if base is None:
        raise ValueError("staged directory must not resolve through a symlink")
    if not base.exists():
        return []
    drafts = []
    for p in sorted(base.rglob("*.md")):
        relative = p.relative_to(base)
        if _safe_staged_path(root, relative) is None:
            raise ValueError("staged draft must not resolve through a symlink")
        if "_rejected" in p.parts or p.name.startswith("_"):
            continue
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError as e:
            raise ValueError("staged draft must not resolve through a symlink") from e
        with os.fdopen(fd, "r", encoding="utf-8") as draft_file:
            meta, body = parse_markdown(draft_file.read())
        drafts.append(Draft(p, meta, body))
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
    live = target.read_text(encoding="utf-8") if target.exists() else ""
    return "".join(
        difflib.unified_diff(
            live.splitlines(keepends=True),
            render(d.node_meta(), d.body).splitlines(keepends=True),
            fromfile=f"live/{d.target}",
            tofile=f"staged/{d.id}",
        )
    )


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
    problems = check_draft(d, root)
    if problems:
        raise ValueError("Draft does not validate:\n" + "\n".join(str(p) for p in problems))
    target = _safe_target_path(root, d.target)
    if target is None:
        raise ValueError("Draft target resolves through a symlink or outside the knowledge graph")
    target.parent.mkdir(parents=True, exist_ok=True)
    target = _safe_target_path(root, d.target)
    if target is None:
        raise ValueError("Draft target resolves through a symlink or outside the knowledge graph")
    target.write_text(render(d.node_meta(), d.body), encoding="utf-8")
    d.path.unlink()
    return target


def reject(node_id: str, note: str, root: Path | None = None) -> Path:
    root = Path(root or KG_ROOT)
    d = find_draft(node_id, root)
    relative = Path("_rejected") / d.path.name
    dest = _safe_staged_path(root, relative)
    if dest is None:
        raise ValueError("rejected draft path must not resolve through a symlink")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest = _safe_staged_path(root, relative)
    if dest is None:
        raise ValueError("rejected draft path must not resolve through a symlink")
    n = 1
    while dest.exists():  # keep every rejection, never overwrite an earlier one
        n += 1
        relative = Path("_rejected") / f"{d.path.stem}.{n}.md"
        dest = _safe_staged_path(root, relative)
        if dest is None:
            raise ValueError("rejected draft path must not resolve through a symlink")
    meta = {**d.meta, "rejected": {"date": dt.date.today().isoformat(), "note": note}}
    dest.write_text(render(meta, d.body), encoding="utf-8")
    d.path.unlink()
    return dest


PENDING_HEADER = """# Pending knowledge graph changes

Generated by `spa kg review reindex` from `knowledge_graph/_staged/`. Read-only: edit the
drafts, not this file. Approve with `spa kg review --approve <id>`.
"""


def pending_index_path(root: Path | None = None) -> Path:
    return Path(root or KG_ROOT).parent / "KG_PENDING_COMMITS.md"


def render_pending_index(root: Path | None = None) -> str:
    root = Path(root or KG_ROOT)
    drafts = list_drafts(root)
    lines = [PENDING_HEADER, f"{len(drafts)} draft(s).", ""]
    if drafts:
        lines += [
            "| id | change | target | proposed | valid | evidence |",
            "|---|---|---|---|---|---|",
        ]
        for d in drafts:
            ok = "yes" if not check_draft(d, root) else "no"
            ev = str(d.staging.get("evidence", "")).replace("|", "\\|")
            lines.append(
                f"| `{d.id}` | {d.change_type} | {d.target} | "
                f"{d.staging.get('proposed', '')} | {ok} | {ev} |"
            )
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
    path = _safe_staged_path(root, relative)
    if path is None:
        raise ValueError("staged draft path must not resolve through a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _safe_staged_path(root, relative)
    if path is None:
        raise ValueError("staged draft path must not resolve through a symlink")
    try:
        with path.open("x", encoding="utf-8") as draft_file:
            draft_file.write(render(full, body.strip() + "\n"))
    except FileExistsError as e:
        raise FileExistsError(f"Draft path {path} already exists") from e
    return path
