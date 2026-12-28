"""Turn extracted facts into staged knowledge graph drafts for human review.

- A table seen in the crawl that the KG does not know becomes a `new` table draft with the
  columns observed and the files that read or write it.
- A known table with columns the node does not document becomes an `update` draft: the live
  node with the extra columns added (descriptions marked TODO).
- A SELECT file with aggregates over known tables only becomes a `new` sql-pattern draft.

Drafts follow the `_staged/` format that `spa kg review` approves. Re-running a crawl merges
new columns into an existing draft instead of replacing it, so reviewer edits survive.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from spa.crawler.extract import UNATTRIBUTED, FileFacts
from spa.crawler.manifest import Artifact
from spa.kg.loader import Graph, load_graph, parse_markdown

TODO = "TODO: describe"
_DATE_COL = re.compile(r"(date|_at$|_ts$|_dt$|^day$|^ds$|timestamp)", re.I)


@dataclass
class TableEvidence:
    full_name: str
    columns: list[str] = field(default_factory=list)
    readers: list[str] = field(default_factory=list)
    writers: list[str] = field(default_factory=list)
    mentions: list[str] = field(default_factory=list)
    joins: list[str] = field(default_factory=list)
    column_sources: dict[str, list[str]] = field(default_factory=dict)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "node"


def _add(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def collect_tables(facts: list[FileFacts]) -> dict[str, TableEvidence]:
    tables: dict[str, TableEvidence] = {}

    def ev(name: str) -> TableEvidence:
        return tables.setdefault(name, TableEvidence(name))

    for f in facts:
        if f.sql:
            for t in f.sql.source_tables:
                _add(ev(t).readers, f.path)
            for t in f.sql.target_tables:
                _add(ev(t).writers, f.path)
            for t, cols in f.sql.columns.items():
                if t != UNATTRIBUTED and t in tables:
                    for c in cols:
                        _add(tables[t].columns, c)
                        _add(tables[t].column_sources.setdefault(c, []), f.path)
            for t, cond in f.sql.joins:
                if t in tables and cond:
                    _add(tables[t].joins, cond)
        for t in (f.config.table_refs if f.config else []) + (f.doc.table_refs if f.doc else []):
            _add(ev(t).mentions, f.path)
    return tables


class _NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True


def _render(meta: dict[str, Any], body: str) -> str:
    fm = yaml.dump(meta, Dumper=_NoAliasDumper, sort_keys=False, allow_unicode=True).strip()
    return f"---\n{fm}\n---\n\n{body.strip()}\n"


def _write_text_atomic(path: Path, text: str) -> None:
    """Replace a generated draft atomically so interruptions cannot truncate it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _alias_for(name: str, taken: set[str]) -> str:
    words = [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]
    base = "".join(w[0] for w in words)[:3] or "t"
    alias, n = base, 2
    while alias in taken:
        alias, n = f"{base}{n}", n + 1
    taken.add(alias)
    return alias


def _guess_date_column(columns: list[str]) -> str:
    return next((c for c in columns if _DATE_COL.search(c)), "TODO_date_column")


class DraftWriter:
    def __init__(
        self, kg_root: Path, source: str, today: dt.date | None = None, graph: Graph | None = None
    ):
        self.kg_root = Path(kg_root)
        self.source = source
        self.today = today or dt.date.today()
        self.graph = graph or load_graph(self.kg_root)
        self.by_full_name = {
            str(n.get("full_name", n.id)).lower(): n for n in self.graph.of_type("table")
        }
        self.aliases = {str(n.get("alias")) for n in self.graph.of_type("table") if n.get("alias")}
        self.assigned: dict[str, str] = {}  # full_name -> draft id

    def _staging(self, change_type: str, target: str, files: list[str]) -> dict[str, Any]:
        shown = ", ".join(files[:3]) + (f" (+{len(files) - 3} more)" if len(files) > 3 else "")
        return {
            "change_type": change_type,
            "target_node": target,
            "evidence": f"crawled from {self.source}: {shown}",
            "proposed": self.today,
        }

    def _table_id(self, full_name: str) -> str:
        if full_name in self.assigned:
            return self.assigned[full_name]
        short = slugify(full_name.rsplit(".", 1)[-1])
        taken = set(self.graph.nodes) | set(self.assigned.values())
        node_id = short if short not in taken else slugify(full_name)
        self.assigned[full_name] = node_id
        return node_id

    def _merge_existing_draft(self, path: Path, columns: dict[str, str]) -> bool:
        meta, body = parse_markdown(path.read_text(encoding="utf-8"))
        have = meta.setdefault("columns", {}) or {}
        added = {c: d for c, d in columns.items() if c not in have}
        if not added:
            return False
        have.update(added)
        meta["columns"] = have
        _write_text_atomic(path, _render(meta, body))
        return True

    def table_draft(self, ev: TableEvidence) -> Artifact | None:
        files = ev.writers + ev.readers + ev.mentions
        live = self.by_full_name.get(ev.full_name) or (
            self.graph.get(slugify(ev.full_name.rsplit(".", 1)[-1]))
            if "." not in ev.full_name
            else None
        )
        if live is not None and live.type == "table":
            documented = {str(c).lower() for c in (live.get("columns") or {})}
            new_cols = [c for c in ev.columns if c.lower() not in documented]
            if not new_cols:
                return None
            meta = dict(live.meta)
            meta["columns"] = {
                **(live.get("columns") or {}),
                **{
                    c: f"{TODO} (seen in {ev.readers[0] if ev.readers else files[0]})"
                    for c in new_cols
                },
            }
            target = live.path.relative_to(self.kg_root).as_posix()
            meta["staging"] = self._staging("update", target, files)
            draft = self.kg_root / "_staged" / "tables" / f"{live.id}.md"
            return self._write(
                draft,
                meta,
                live.body,
                live.id,
                "update",
                target,
                files,
                {c: meta["columns"][c] for c in new_cols},
            )

        node_id = self._table_id(ev.full_name)
        columns = {c: TODO for c in ev.columns}
        target = f"core/tables/{node_id}.md"
        meta: dict[str, Any] = {
            "id": node_id,
            "title": f"{ev.full_name} (crawled; confirm title)",
            "type": "table",
            "last_verified": self.today,
            "related": [],
            "full_name": ev.full_name,
            "alias": _alias_for(node_id, self.aliases),
            "grain": "TODO: one row per ...",
            "date_column": _guess_date_column(ev.columns),
            "columns": columns or {"TODO_column": TODO},
            "staging": self._staging("new", target, files),
        }
        lines = [
            "## Purpose",
            "",
            "TODO: what this table is for.",
            "",
            "## Caveats",
            "",
            "- Generated by the crawler. Confirm grain, date column and mandatory filters.",
            "",
            "## Lineage",
            "",
        ]
        lines += [f"- Written by `{p}`" for p in ev.writers]
        lines += [f"- Read by `{p}`" for p in ev.readers]
        lines += [f"- Mentioned in `{p}`" for p in ev.mentions]
        if ev.column_sources:
            lines += ["", "## Column evidence", ""]
            for column in ev.columns:
                sources = ev.column_sources.get(column, [])
                if sources:
                    lines.append(
                        f"- `{column}` was extracted from "
                        + ", ".join(f"`{source}`" for source in sources)
                    )
        if ev.joins:
            lines += ["", "## Joins seen", ""] + [f"- `{j}`" for j in ev.joins]
        draft = self.kg_root / "_staged" / "tables" / f"{node_id}.md"
        return self._write(draft, meta, "\n".join(lines), node_id, "new", target, files, columns)

    def _write(
        self,
        draft: Path,
        meta: dict,
        body: str,
        node_id: str,
        change_type: str,
        target: str,
        files: list[str],
        columns: dict[str, str],
    ) -> Artifact | None:
        if draft.exists():
            if not self._merge_existing_draft(draft, columns):
                return None
        else:
            _write_text_atomic(draft, _render(meta, body))
        return Artifact(
            node_id, "table", change_type, draft.relative_to(self.kg_root).as_posix(), target, files
        )

    def sql_pattern_draft(self, f: FileFacts) -> Artifact | None:
        if not f.sql or f.sql.target_tables or not f.sql.aggregates or not f.sql.source_tables:
            return None
        table_ids = []
        for t in f.sql.source_tables:
            node = self.by_full_name.get(t)
            if node is None:
                return None
            table_ids.append(node.id)
        node_id = slugify(PurePosixPath(f.path).stem)
        draft = self.kg_root / "_staged" / "sql-patterns" / f"{node_id}.md"
        if node_id in self.graph.nodes or draft.exists():
            return None
        target = f"core/sql-patterns/{node_id}.md"
        meta = {
            "id": node_id,
            "title": f"{PurePosixPath(f.path).stem} (crawled; confirm title)",
            "type": "sql-pattern",
            "last_verified": self.today,
            "related": list(dict.fromkeys(table_ids)),
            "queries_tables": list(dict.fromkeys(table_ids)),
            "computes_metrics": [],
            "staging": self._staging("new", target, [f.path]),
        }
        sql = ";\n\n".join(f.sql.statements)
        body = (
            "## When to use\n\nTODO: the question this query answers.\n\n"
            f"## SQL\n\n```sql\n{sql}\n```\n\n"
            "## Notes\n\n"
            + "\n".join(f"- Aggregate `{name}`: `{expr}`" for name, expr in f.sql.aggregates)
            + f"\n- Source: `{f.path}`. Map aggregates to metric nodes in `computes_metrics`.\n"
        )
        _write_text_atomic(draft, _render(meta, body))
        return Artifact(
            node_id,
            "sql-pattern",
            "new",
            draft.relative_to(self.kg_root).as_posix(),
            target,
            [f.path],
        )


def generate_drafts(
    facts: list[FileFacts], kg_root: Path, source: str, today: dt.date | None = None
) -> list[Artifact]:
    writer = DraftWriter(kg_root, source, today)
    artifacts: list[Artifact] = []
    for ev in collect_tables(facts).values():
        if (art := writer.table_draft(ev)) is not None:
            artifacts.append(art)
    for f in facts:
        if (art := writer.sql_pattern_draft(f)) is not None:
            artifacts.append(art)
    return artifacts


def tables_by_file(facts: list[FileFacts]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for f in facts:
        out[f.path] = f.tables()
    return dict(out)
