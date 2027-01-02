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
_COMMIT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")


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


def _path_history(
    repo: Path,
    relative_path: str,
    *,
    max_count: int | None,
) -> list[tuple[str, str, str, str]]:
    """Return commit metadata with the path used at each point in Git-detected history."""
    args = [
        "log",
        "--follow",
        "--find-renames",
        "--name-status",
        "-z",
        "--format=%H%x00%cI%x00%s%x00",
    ]
    if max_count is not None:
        args.append(f"--max-count={max_count}")
    args.extend(("--", relative_path))
    tokens = _git(repo, *args).split("\x00")
    current_path = relative_path
    records: list[tuple[str, str, str, str]] = []
    index = 0
    while index < len(tokens):
        if not tokens[index]:
            index += 1
            continue
        if index + 3 >= len(tokens):
            raise SpaError("cannot interpret committed KG path history")
        commit, committed_at, subject = tokens[index : index + 3]
        if not _COMMIT_ID.fullmatch(commit):
            raise SpaError("cannot interpret committed KG path history")
        index += 3
        if not tokens[index]:
            index += 1
        if index >= len(tokens):
            raise SpaError("cannot interpret committed KG path history")
        status = tokens[index].lstrip("\r\n")
        index += 1
        if status.startswith(("R", "C")):
            if index + 1 >= len(tokens):
                raise SpaError("cannot interpret committed KG rename history")
            old_path, new_path = tokens[index : index + 2]
            index += 2
            if new_path != current_path:
                raise SpaError("committed KG rename history does not match the current path")
            record_path = current_path
            current_path = old_path
        else:
            if index >= len(tokens):
                raise SpaError("cannot interpret committed KG path history")
            record_path = tokens[index]
            index += 1
            if record_path != current_path:
                raise SpaError("committed KG path history does not match the tracked path")
        records.append((commit, committed_at, subject, record_path))
    return records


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
    became true. Git-detected renames are followed. Copies and renames that Git cannot
    identify are not treated as continuous node history.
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

    entries: list[dict[str, Any]] = []
    for commit, committed_at, subject, version_path in _path_history(
        resolved_repo, relative_path, max_count=limit + 1
    ):
        try:
            committed = datetime.fromisoformat(committed_at)
        except ValueError:
            continue
        entries.append(
            {
                "commit": commit,
                "committed_at": committed_at,
                "subject": _safe_subject(subject),
                **(_version(resolved_repo, commit, version_path) or {}),
                "_committed": committed,
            }
        )

    entries.sort(key=lambda item: item["_committed"], reverse=True)
    has_more = len(entries) > limit
    entries = entries[:limit]
    if as_of is not None:
        selected = None
        as_of_end = datetime.fromisoformat(f"{as_of.isoformat()}T23:59:59+00:00")
        snapshots = []
        for record in _path_history(resolved_repo, relative_path, max_count=None):
            try:
                committed = datetime.fromisoformat(record[1])
            except ValueError:
                continue
            if committed <= as_of_end:
                snapshots.append((committed, record))
        if snapshots:
            _, (commit, committed_at, subject, version_path) = max(
                snapshots, key=lambda item: item[0]
            )
            try:
                committed = datetime.fromisoformat(committed_at)
            except ValueError:
                committed = None
            if committed is not None:
                selected = {
                    "commit": commit,
                    "committed_at": committed_at,
                    "subject": _safe_subject(subject),
                    **(_version(resolved_repo, commit, version_path) or {}),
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
            "date_semantics": "latest commit to this node path, including Git-detected renames, with committer date on or before the requested UTC date",
            "limitation": "Git commit dates do not prove when a business fact became true. Git may not detect heavily rewritten renames; copies are not followed.",
        }

    clean_entries = [
        {key: value for key, value in item.items() if key != "_committed"} for item in entries
    ]
    return {
        "node_path": relative_path,
        "history": clean_entries,
        "history_truncated": has_more,
        "limitation": "Git commit dates do not prove when a business fact became true. Git may not detect heavily rewritten renames; copies are not followed.",
    }
