"""The MCP server's only write path: propose a node as a staged draft.

Drafts land in `knowledge_graph/_staged/<dir>/<id>.md` with a `staging:` block, the format
that `spa kg review` approves or rejects. Live nodes are never written here, whatever the
backend: markdown is the system of record and a person promotes drafts.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import secrets
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from mcp_server.kgstore import DIR_TO_TYPE, BaseStore, type_for_path

CHANGE_TYPES = ("new", "update", "deprecate")
ID_RE = re.compile(r"[a-z0-9][a-z0-9_\-]*")
TYPE_TO_DIR = {t: d for d, t in DIR_TO_TYPE.items()}
FACET_FOR_DIR = {
    "metrics": "core",
    "tables": "core",
    "segments": "core",
    "dimensions": "core",
    "sql-patterns": "core",
    "lexicon": "core",
    "analysis-patterns": "methodology",
    "analytical": "methodology",
    "business-context": "context",
    "data-incidents": "log",
    "findings": "log",
}
RESERVED_FIELDS = {"staging", "id", "type"}


SQL_FIELD_TYPES = {"table", "metric"}
_PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*(\.[A-Za-z_][A-Za-z0-9_$]*){0,2}")


class StagingError(ValueError):
    pass


def _safe_directory_flags() -> int:
    """Return flags required for descriptor-relative, no-follow staging writes."""
    if (
        not hasattr(os, "O_DIRECTORY")
        or not hasattr(os, "O_NOFOLLOW")
        or os.open not in getattr(os, "supports_dir_fd", set())
        or os.mkdir not in getattr(os, "supports_dir_fd", set())
    ):
        raise StagingError("safe staged-draft writes are unavailable on this platform")
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _open_staging_directory(parent_fd: int, name: str) -> int:
    """Open or create a real child directory without following symlinks."""
    flags = _safe_directory_flags()
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError:
        try:
            os.mkdir(name, dir_fd=parent_fd)
        except FileExistsError:
            # Another writer created it; validate it with the same no-follow open.
            pass
        return os.open(name, flags, dir_fd=parent_fd)


def _sql_field_errors(fields: dict[str, Any]) -> list[str]:
    """Reject identifiers and filters that tooling would interpolate into SQL unsafely."""
    try:
        from spa.kg.validate import table_field_errors
    except ImportError:  # server running without the spa package: names only, no filters
        out = [
            f"`{k}` must be a plain identifier"
            for k in ("full_name", "alias", "date_column")
            if k in fields and not _PLAIN_NAME.fullmatch(str(fields[k]))
        ]
        if fields.get("mandatory_filters"):
            out.append("mandatory_filters can only be staged when the spa package is installed")
        return out
    return table_field_errors(fields)


def default_target(node_type: str, node_id: str) -> str:
    folder = TYPE_TO_DIR[node_type]
    return f"{FACET_FOR_DIR.get(folder, 'core')}/{folder}/{node_id}.md"


def _check_target(target: str, node_type: str) -> str:
    p = PurePosixPath(target)
    if p.is_absolute() or ".." in p.parts or p.suffix != ".md":
        raise StagingError("target_node must be a relative .md path inside the KG")
    if any(part.startswith("_") for part in p.parts):
        raise StagingError("target_node cannot point into _staged/ or _templates/")
    if type_for_path(str(p)) != node_type:
        raise StagingError(f"target_node {target} is not under a {node_type} directory")
    return str(p)


class _NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True


def render_draft(meta: dict[str, Any], body: str) -> str:
    fm = yaml.dump(meta, Dumper=_NoAliasDumper, sort_keys=False, allow_unicode=True).strip()
    return f"---\n{fm}\n---\n\n{body.strip()}\n"


def stage_draft(
    kg_root: Path,
    node_type: str,
    node_id: str,
    fields: dict[str, Any] | None,
    body: str,
    evidence: str,
    change_type: str = "new",
    target_node: str | None = None,
    store: BaseStore | None = None,
    today: dt.date | None = None,
) -> Path:
    """Write one draft and return its path. Raises StagingError on any invalid input.

    An existing draft is never replaced: MCP clients are not identified, so letting one
    overwrite a draft would let any client rewrite another's proposal under review.
    """
    if node_type not in TYPE_TO_DIR:
        raise StagingError(f"unknown node type {node_type!r}")
    if not ID_RE.fullmatch(node_id or ""):
        raise StagingError("id must be lowercase letters, digits, '_' or '-'")
    if change_type not in CHANGE_TYPES:
        raise StagingError(f"change_type must be one of {CHANGE_TYPES}")
    if not evidence or not evidence.strip():
        raise StagingError("evidence is required: say what the proposal is based on")
    fields = dict(fields or {})
    if bad := RESERVED_FIELDS & set(fields):
        raise StagingError(f"fields may not set {sorted(bad)}; pass id/type as arguments")
    if node_type in SQL_FIELD_TYPES and (problems := _sql_field_errors(fields)):
        raise StagingError("unsafe SQL fields: " + "; ".join(problems))

    live = store.get(node_id) if store else None
    if target_node is None:
        if change_type != "new" and live is not None:
            target_node = live.path
        else:
            target_node = default_target(node_type, node_id)
    target_node = _check_target(target_node, node_type)
    if change_type == "new" and live is not None:
        raise StagingError(
            f"node {node_id!r} already exists at {live.path}; use change_type=update"
        )
    if change_type != "new" and store is not None and live is None:
        raise StagingError(f"node {node_id!r} does not exist to {change_type}")

    today = today or dt.date.today()
    meta: dict[str, Any] = {
        "id": node_id,
        "title": fields.pop("title", node_id.replace("_", " ").replace("-", " ").capitalize()),
        "type": node_type,
        "last_verified": fields.pop("last_verified", today),
        "related": fields.pop("related", []),
        **fields,
        "staging": {
            "change_type": change_type,
            "target_node": target_node,
            "evidence": " ".join(evidence.split()),
            "proposed": today,
        },
    }
    staged_root = Path(kg_root) / "_staged"
    path = staged_root / TYPE_TO_DIR[node_type] / f"{node_id}.md"
    temporary = f".{node_id}.{secrets.token_hex(8)}.tmp"
    type_fd: int | None = None
    file_fd: int | None = None
    try:
        directory_flags = _safe_directory_flags()
        root_fd = os.open(kg_root, directory_flags)
        try:
            staged_fd = _open_staging_directory(root_fd, "_staged")
        finally:
            os.close(root_fd)
        try:
            type_fd = _open_staging_directory(staged_fd, TYPE_TO_DIR[node_type])
        finally:
            os.close(staged_fd)
        file_fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o666,
            dir_fd=type_fd,
        )
        with os.fdopen(file_fd, "w", encoding="utf-8") as fh:
            file_fd = None
            fh.write(render_draft(meta, body or ""))
            fh.flush()
            os.fsync(fh.fileno())

        # Publish only after the full draft is durable. A hard link is atomic and fails
        # if a draft already exists, preserving the review queue's no-overwrite rule.
        os.link(
            temporary,
            f"{node_id}.md",
            src_dir_fd=type_fd,
            dst_dir_fd=type_fd,
            follow_symlinks=False,
        )
        os.unlink(temporary, dir_fd=type_fd)
        os.fsync(type_fd)
    except FileExistsError:
        raise StagingError(
            f"a draft already exists at {path.relative_to(kg_root)}; a person must approve or "
            "reject it (`spa kg review`) before another can be staged"
        ) from None
    except OSError as exc:
        raise StagingError(
            f"cannot safely access staging directory: {exc.strerror or exc}"
        ) from exc
    finally:
        if file_fd is not None:
            os.close(file_fd)
        if type_fd is not None:
            try:
                os.unlink(temporary, dir_fd=type_fd)
            except FileNotFoundError:
                pass
            finally:
                os.close(type_fd)
    return path
