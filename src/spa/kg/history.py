"""Read committed history for one knowledge-graph node without changing the worktree."""

from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any

from spa.errors import SpaError
from spa.kg.loader import parse_markdown
from spa.paths import REPO_ROOT

_SOURCE_SECTION = re.compile(r"(?ms)^## Source\s*\n(.*?)(?=^## |\Z)")
_SOURCE_ID = re.compile(r"\bsrc-[a-z0-9][a-z0-9_-]*\b")


def _git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SpaError(f"cannot read committed KG history: {exc}") from exc
    return result.stdout


def _version(repo: Path, commit: str, relative_path: str) -> dict[str, Any] | None:
    try:
        raw = _git(repo, "show", f"{commit}:{relative_path}")
    except SpaError:
        return None
    try:
        metadata, body = parse_markdown(raw)
    except (ValueError, TypeError):
        metadata, body = {}, raw
    verified = metadata.get("last_verified")
    if isinstance(verified, date):
        verified = verified.isoformat()
    elif verified is not None:
        verified = str(verified)
    source_match = _SOURCE_SECTION.search(body)
    source_ids = sorted(set(_SOURCE_ID.findall(source_match.group(1)))) if source_match else []
    return {
        "last_verified": verified,
        "source_ids": source_ids,
        "content_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }


def _safe_subject(subject: str) -> str:
    """Keep terminal control characters from Git metadata out of text and JSON output."""
    return "".join(character for character in subject if character.isprintable())[:240]


def node_history(
    node_path: Path,
    *,
    as_of: date | None = None,
    limit: int = 20,
    repo: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Return commit metadata and source-citation metadata for a node's history.

    The command reads Git objects only. It does not expose historical node bodies or
    change the worktree. Commit dates are repository metadata, not proof of when a fact
    became true. Renames are not followed; history is scoped to the current node path.
    """
    if not 1 <= limit <= 100:
        raise SpaError("history limit must be from 1 to 100")
    resolved_repo = repo.resolve()
    resolved_path = node_path.resolve()
    try:
        relative_path = resolved_path.relative_to(resolved_repo).as_posix()
    except ValueError as exc:
        raise SpaError(
            "KG node is outside the project repository; Git history is unavailable"
        ) from exc
    if not relative_path.startswith("knowledge_graph/"):
        raise SpaError("KG node path is not inside the repository knowledge_graph directory")

    # NUL separates fields so punctuation in commit subjects does not change the record.
    output = _git(
        resolved_repo,
        "log",
        "--format=%H%x00%cI%x00%s",
        f"--max-count={limit + 1}",
        "--",
        relative_path,
    )
    entries: list[dict[str, Any]] = []
    for row in output.split("\n"):
        parts = row.split("\x00", 2)
        if len(parts) != 3:
            continue
        commit, committed_at, subject = parts
        try:
            committed = datetime.fromisoformat(committed_at)
        except ValueError:
            continue
        entries.append(
            {
                "commit": commit,
                "committed_at": committed_at,
                "subject": _safe_subject(subject),
                **(_version(resolved_repo, commit, relative_path) or {}),
                "_committed": committed,
            }
        )

    entries.sort(key=lambda item: item["_committed"], reverse=True)
    has_more = len(entries) > limit
    entries = entries[:limit]
    if as_of is not None:
        snapshot_output = _git(
            resolved_repo,
            "log",
            "--format=%H%x00%cI%x00%s",
            "--max-count=1",
            f"--before={as_of.isoformat()}T23:59:59+00:00",
            "--",
            relative_path,
        )
        snapshot_parts = snapshot_output.rstrip("\n").split("\x00", 2)
        selected = None
        if len(snapshot_parts) == 3:
            commit, committed_at, subject = snapshot_parts
            try:
                committed = datetime.fromisoformat(committed_at)
            except ValueError:
                committed = None
            if committed is not None:
                selected = {
                    "commit": commit,
                    "committed_at": committed_at,
                    "subject": _safe_subject(subject),
                    **(_version(resolved_repo, commit, relative_path) or {}),
                    "_committed": committed,
                }
        clean_entries = [
            {key: value for key, value in item.items() if key != "_committed"} for item in entries
        ]
        clean_selected = (
            {key: value for key, value in selected.items() if key != "_committed"}
            if selected
            else None
        )
        return {
            "node_path": relative_path,
            "as_of": as_of.isoformat(),
            "snapshot": clean_selected,
            "history": clean_entries,
            "history_truncated": has_more,
            "date_semantics": "latest commit to this path with committer date on or before the requested UTC date",
            "limitation": "Git commit dates do not prove when a business fact became true; path renames are not followed.",
        }

    clean_entries = [
        {key: value for key, value in item.items() if key != "_committed"} for item in entries
    ]
    return {
        "node_path": relative_path,
        "history": clean_entries,
        "history_truncated": has_more,
        "limitation": "Git commit dates do not prove when a business fact became true; path renames are not followed.",
    }
