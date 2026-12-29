"""Report metric nodes that may be affected by changed SQL source files."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

from spa.crawler.classify import Category, classify
from spa.crawler.extract import extract
from spa.crawler.fetcher import MAX_FILE_BYTES, wanted
from spa.kg.loader import Graph


class ChangeImpactError(ValueError):
    """The requested local change-impact analysis could not run."""


def _git_changes(root: Path, base: str) -> dict[str, str]:
    """Return changed tracked and untracked paths with their change type."""
    if not base.strip() or base.startswith("-"):
        raise ChangeImpactError("base reference must be a non-option Git revision")
    try:
        diff = subprocess.run(
            [
                "git",
                "diff",
                "--name-status",
                "-z",
                "--no-renames",
                "--diff-filter=ACDMR",
                base,
                "--",
            ],
            cwd=root,
            check=True,
            capture_output=True,
        )
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=root,
            check=True,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise ChangeImpactError("git is required for change-impact analysis") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise ChangeImpactError(f"git could not compare with base {base!r}: {detail}") from exc
    tokens = diff.stdout.split(b"\0")
    changes: dict[str, str] = {}
    index = 0
    while index + 1 < len(tokens):
        status, raw_path = tokens[index : index + 2]
        index += 2
        if not status or not raw_path:
            continue
        changes[raw_path.decode("utf-8", errors="surrogateescape")] = status.decode("ascii")
    for raw_path in untracked.stdout.split(b"\0"):
        if raw_path:
            changes.setdefault(raw_path.decode("utf-8", errors="surrogateescape"), "A")
    return dict(sorted(changes.items()))


def _resolve_base_commit(root: Path, base: str) -> str:
    """Resolve a user-supplied ref once so later Git commands use an object ID."""
    if not base.strip() or base.startswith("-"):
        raise ChangeImpactError("base reference must be a non-option Git revision")
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", f"{base}^{{commit}}"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise ChangeImpactError("git is required for change-impact analysis") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip()
        raise ChangeImpactError(f"git could not resolve base {base!r}: {detail}") from exc
    return result.stdout.strip()


def _safe_tree_path(relative: str) -> str:
    """Validate a Git tree path before using it in a revision:path expression."""
    path = PurePosixPath(relative)
    if (
        not relative
        or "\0" in relative
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in relative.split("/"))
    ):
        raise OSError("path is not a safe repository-relative Git path")
    return path.as_posix()


def _read_worktree_file(root: Path, relative: str) -> str:
    path = root / relative
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root) or path.is_symlink():
        raise OSError("path is not a regular repository file")
    discovered = path.lstat()
    if not stat.S_ISREG(discovered.st_mode) or discovered.st_size > MAX_FILE_BYTES:
        raise OSError("file is not regular or is too large")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        opened = os.fstat(descriptor)
        if (
            not stat.S_ISREG(opened.st_mode)
            or (opened.st_dev, opened.st_ino) != (discovered.st_dev, discovered.st_ino)
            or opened.st_size > MAX_FILE_BYTES
        ):
            raise OSError("file changed while it was opened")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            data = stream.read(MAX_FILE_BYTES + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(data) > MAX_FILE_BYTES or b"\0" in data[:4096]:
        raise OSError("file is too large or is not text")
    return data.decode("utf-8")


def _read_base_file(root: Path, base: str, relative: str) -> str:
    """Read a regular-size text blob from the selected Git base revision."""
    relative = _safe_tree_path(relative)
    try:
        object_id = subprocess.run(
            ["git", "rev-parse", "--verify", f"{base}:{relative}"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        result = subprocess.run(
            ["git", "cat-file", "blob", object_id],
            cwd=root,
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise OSError(f"cannot read file from base: {detail}") from exc
    data = result.stdout
    if len(data) > MAX_FILE_BYTES or b"\0" in data[:4096]:
        raise OSError("file from base is too large or is not text")
    return data.decode("utf-8")


def _table_index(graph: Graph) -> dict[str, Any]:
    index: dict[str, Any] = {}
    for node in graph.of_type("table"):
        for name in (node.id, node.get("full_name")):
            if name:
                index[str(name).casefold()] = node
    return index


def _metric_table_names(metric: Any) -> set[str]:
    names: set[str] = set()
    table = metric.get("table")
    if table:
        names.add(str(table).casefold())
    names.update(str(node_id).casefold() for node_id in metric.related)
    return names


def _metric_impacts(
    graph: Graph, changed_tables: set[str], table_index: dict[str, Any]
) -> list[dict[str, str]]:
    table_ids = {table_index[name].id for name in changed_tables if name in table_index}
    table_full_names = {
        str(table_index[name].get("full_name", table_index[name].id)).casefold()
        for name in changed_tables
        if name in table_index
    }
    impacted: list[dict[str, str]] = []
    for metric in graph.of_type("metric"):
        refs = _metric_table_names(metric)
        matched = sorted(refs & (table_ids | table_full_names))
        if matched:
            impacted.append(
                {
                    "id": metric.id,
                    "title": metric.title,
                    "table_refs": ", ".join(matched),
                    "path": metric.path.relative_to(graph.root).as_posix(),
                }
            )
    return impacted


def analyze_change_impact(graph: Graph, repo_root: Path, base: str) -> dict[str, Any]:
    """Map changed local SQL/Python files to documented table and metric nodes.

    The result is a conservative candidate report. Dynamic SQL and indirect dependencies can
    be missing, so it does not claim complete lineage or prove that a metric changed.
    """
    root = Path(repo_root).resolve()
    if not root.is_dir():
        raise ChangeImpactError(f"repository root is not a directory: {root}")
    try:
        repo = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise ChangeImpactError("git is required for change-impact analysis") from exc
    except subprocess.CalledProcessError as exc:
        raise ChangeImpactError("current directory is not inside a Git repository") from exc
    root = Path(repo.stdout.strip()).resolve()
    resolved_base = _resolve_base_commit(root, base)
    try:
        changes = _git_changes(root, resolved_base)
    except ChangeImpactError:
        raise
    except OSError as exc:
        raise ChangeImpactError(f"cannot inspect repository paths: {exc}") from exc

    table_index = _table_index(graph)
    files: list[dict[str, Any]] = []
    affected_tables: set[str] = set()
    skipped: list[dict[str, str]] = []
    filtered_count = 0

    for relative, change_type in changes.items():
        if not wanted(relative):
            # Do not echo excluded paths. Their names can reveal sensitive local context.
            filtered_count += 1
            continue
        try:
            content = (
                _read_base_file(root, resolved_base, relative)
                if change_type == "D"
                else _read_worktree_file(root, relative)
            )
            prior_content = (
                _read_base_file(root, resolved_base, relative) if change_type == "M" else None
            )
        except (OSError, UnicodeError):
            skipped.append(
                {
                    "path": relative,
                    "reason": "deleted file content or current file cannot be read as UTF-8",
                }
            )
            continue

        category = classify(relative, content)
        facts = (
            extract(relative, content, category)
            if category in {Category.SQL, Category.PYTHON_SQL}
            else None
        )
        prior_category = classify(relative, prior_content) if prior_content is not None else None
        prior_facts = (
            extract(relative, prior_content, prior_category)
            if prior_content is not None and prior_category in {Category.SQL, Category.PYTHON_SQL}
            else None
        )
        current_sql = facts.sql if facts is not None else None
        prior_sql = prior_facts.sql if prior_facts is not None else None
        if current_sql is None and prior_sql is None:
            continue
        source_tables = sorted(set(current_sql.source_tables)) if current_sql else []
        target_tables = sorted(set(current_sql.target_tables)) if current_sql else []
        prior_source_tables = sorted(set(prior_sql.source_tables)) if prior_sql else []
        prior_target_tables = sorted(set(prior_sql.target_tables)) if prior_sql else []
        current_references = set(source_tables) | set(target_tables)
        prior_references = set(prior_source_tables) | set(prior_target_tables)
        referenced = current_references | prior_references
        affected_tables.update(referenced)
        matched_ids = {
            table_index[name.casefold()].id for name in referenced if name.casefold() in table_index
        }
        metrics = _metric_impacts(graph, referenced, table_index)
        parse_fallbacks = (current_sql.parse_errors if current_sql else 0) + (
            prior_sql.parse_errors if prior_sql else 0
        )
        files.append(
            {
                "path": relative,
                "change_type": change_type,
                "source_tables": source_tables,
                "target_tables": target_tables,
                "prior_source_tables": prior_source_tables,
                "prior_target_tables": prior_target_tables,
                "added_source_tables": sorted(set(source_tables) - set(prior_source_tables))
                if prior_content is not None
                else [],
                "removed_source_tables": sorted(set(prior_source_tables) - set(source_tables))
                if prior_content is not None
                else [],
                "added_target_tables": sorted(set(target_tables) - set(prior_target_tables))
                if prior_content is not None
                else [],
                "removed_target_tables": sorted(set(prior_target_tables) - set(target_tables))
                if prior_content is not None
                else [],
                "documented_tables": sorted(matched_ids),
                "potential_metrics": [metric["id"] for metric in metrics],
                "parse_fallbacks": parse_fallbacks,
                "lineage_note": (
                    "parser fallback used; table references may be incomplete"
                    if parse_fallbacks
                    else "static SQL references only; dynamic or indirect lineage may be missing"
                ),
            }
        )

    all_metrics = _metric_impacts(graph, affected_tables, table_index)
    return {
        "base": base,
        "files_analyzed": len(files),
        "files": files,
        "potential_metrics": all_metrics,
        "unmapped_tables": sorted(
            name for name in affected_tables if name.casefold() not in table_index
        ),
        "filtered_sensitive_or_generated_files": filtered_count,
        "skipped_files": skipped,
        "limitations": [
            "This is a static candidate report. It does not prove that a metric changed.",
            "Dynamic SQL, runtime-generated queries, and indirect transformations may be missed.",
            "A parser fallback can recover table names without complete SQL semantics.",
        ],
    }
