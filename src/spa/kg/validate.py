"""Validate knowledge graph nodes against SCHEMA.md. This is what CI and the pre-commit hook run.

Errors block a merge. Warnings (stale nodes, missing headings, long files) only fail with
`strict=True`.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from spa.errors import UnsafeSQLError
from spa.kg.loader import Graph, Node, load_graph
from spa.kg.taxonomy import (
    ENUMS,
    TYPE_HEADINGS,
    TYPE_REQUIRED,
    UNIVERSAL_REQUIRED,
    id_ok,
)

STALE_DAYS = 180
MAX_LINES = 400
REF_FIELDS = (
    "related",
    "queries_tables",
    "computes_metrics",
    "analyzes",
    "affects_metrics",
    "metrics",
    "segments",
)
REF_TYPES = {
    "queries_tables": "table",
    "computes_metrics": "metric",
    "analyzes": "metric",
    "affects_metrics": "metric",
    "metrics": "metric",
    "segments": "segment",
}
TABLE_REF_TYPES = {"metric", "segment", "dimension"}


@dataclass
class Issue:
    path: Path
    message: str
    severity: str  # "error" | "warning" | "stale"

    def __str__(self) -> str:
        return f"{self.severity.upper():7} {self.path}: {self.message}"


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)
    n_nodes: int = 0
    checked: int = 0

    def errors(self, strict: bool = False, fail_stale: bool = False) -> list[Issue]:
        """Blocking issues. Staleness blocks only with `fail_stale`, so a clean checkout does
        not start failing CI on a calendar date; run it as a scheduled freshness check."""
        return [
            i
            for i in self.issues
            if i.severity == "error"
            or (strict and i.severity == "warning")
            or (fail_stale and i.severity == "stale")
        ]

    def ok(self, strict: bool = False, fail_stale: bool = False) -> bool:
        return not self.errors(strict, fail_stale)


def _as_date(value: object) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        return None


def table_field_errors(meta: dict, dialect: str | None = None) -> list[str]:
    """Problems with the table fields that tooling interpolates into SQL.

    Freshness probes and the query builder put `full_name`, `alias`, `date_column`, column
    names and `mandatory_filters.sql` into SQL text, so each must be a plain identifier (or one
    predicate) before a node is accepted. Staging, approval and validation all call this.
    """
    from spa.sql.backends import configured_dialect
    from spa.sql.guard import check_filter_sql, is_identifier, is_qualified_name

    dialect = dialect or configured_dialect()

    out = []
    if "full_name" in meta and not is_qualified_name(meta["full_name"]):
        out.append("`full_name` must be `table`, `schema.table` or `catalog.schema.table`")
    if "alias" in meta and not is_identifier(meta["alias"]):
        out.append("`alias` must be a plain identifier")
    if "date_column" in meta and not is_qualified_name(meta["date_column"], max_parts=2):
        out.append("`date_column` must be a column name, optionally `alias.column`")
    fresh = meta.get("freshness_column")
    if fresh not in (None, False, "none") and not is_identifier(fresh):
        out.append("`freshness_column` must be a column name, or `none` to opt out")
    columns = meta.get("columns")
    names = columns if isinstance(columns, dict | list) else []
    literals = meta.get("known_literals")
    names = [*names, *(literals if isinstance(literals, dict) else [])]
    if bad := [str(c) for c in names if not is_identifier(c)]:
        out.append(f"column names must be plain identifiers: {', '.join(map(repr, bad[:5]))}")
    for f in meta.get("mandatory_filters") or []:
        if not isinstance(f, dict):
            continue
        if "column" in f and not is_qualified_name(f["column"], max_parts=2):
            out.append(f"mandatory filter column {f['column']!r} is not a plain identifier")
        if "sql" in f:
            try:
                check_filter_sql(str(f["sql"]), dialect)
            except UnsafeSQLError as e:
                out.append(f"mandatory filter `{f['sql']}` is not a single safe predicate: {e}")
    return out


def _declared_column_names(table: Node) -> set[str]:
    columns = table.get("columns")
    if isinstance(columns, dict):
        return {str(name) for name in columns}
    if isinstance(columns, list):
        return {str(name) for name in columns}
    return set()


def _date_column_error(value: object, table: Node, *, field: str) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    parts = value.split(".")
    if len(parts) == 2 and parts[0] != table.get("alias"):
        return (
            f"`{field}` alias `{parts[0]}` does not match table `{table.id}` "
            f"alias `{table.get('alias')}`"
        )
    name = parts[-1]
    if name not in _declared_column_names(table):
        return f"`{field}` `{value}` is not declared by table `{table.id}`"
    return None


def check_node(
    node: Node,
    graph: Graph,
    today: dt.date | None = None,
    dialect: str | None = None,
) -> list[Issue]:
    today = today or dt.date.today()
    if dialect is None:
        from spa.sql.backends import configured_dialect

        dialect = configured_dialect()
    out: list[Issue] = []

    def err(msg: str) -> None:
        out.append(Issue(node.path, msg, "error"))

    def warn(msg: str) -> None:
        out.append(Issue(node.path, msg, "warning"))

    meta = node.meta
    for key in (*UNIVERSAL_REQUIRED, *TYPE_REQUIRED.get(node.type, ())):
        if key not in meta:
            err(f"missing required field `{key}`")
    if meta.get("type") and meta["type"] != node.type:
        err(f"type `{meta['type']}` does not match directory type `{node.type}`")
    if not id_ok(node.type, node.id, node.path.stem):
        err(f"id `{node.id}` breaks the id rule for {node.type} (file `{node.path.name}`)")
    verified = _as_date(meta.get("last_verified"))
    if "last_verified" in meta and verified is None:
        err("`last_verified` is not a YYYY-MM-DD date")
    elif verified and (today - verified).days > STALE_DAYS:
        out.append(Issue(node.path, f"last verified {(today - verified).days} days ago", "stale"))

    for key in REF_FIELDS:
        value = meta.get(key)
        if value is None:
            continue
        if not isinstance(value, list):
            err(f"`{key}` must be a list of node ids")
            continue
        for ref in value:
            ref = str(ref)
            if "/" in ref or ref.endswith(".md") or ref.startswith("[["):
                err(f"`{key}` entry `{ref}` must be a bare node id, not a path or link")
            elif ref not in graph.nodes:
                err(f"`{key}` references unknown node `{ref}`")
            elif expected_type := REF_TYPES.get(key):
                target = graph.nodes[ref]
                if target.type != expected_type:
                    err(
                        f"`{key}` reference `{ref}` must name a {expected_type} node, "
                        f"not a {target.type} node"
                    )

    for (node_type, key), allowed in ENUMS.items():
        if node.type != node_type or key not in meta:
            continue
        value = meta[key]
        if not isinstance(value, str | bool | int) or value not in allowed:
            err(f"`{key}` is `{value}`; allowed: {', '.join(sorted(map(str, allowed)))}")

    if node.type in TABLE_REF_TYPES and "table" in meta:
        target = graph.get(str(meta["table"]))
        if target is None or target.type != "table":
            err(f"`table` `{meta['table']}` is not a table node")
        elif node.type == "metric":
            if problem := _date_column_error(meta.get("date_column"), target, field="date_column"):
                err(problem)
    if node.type == "metric":
        rng = meta.get("valid_range")
        numeric = (
            isinstance(rng, list)
            and len(rng) == 2
            and all(isinstance(x, int | float) and not isinstance(x, bool) for x in rng)
        )
        if not (numeric and rng[0] < rng[1]):
            err("`valid_range` must be [low, high] numbers with low < high")
    if node.type in {"table", "metric"}:
        for problem in table_field_errors(meta, dialect):
            err(problem)
    if node.type == "table":
        if problem := _date_column_error(meta.get("date_column"), node, field="date_column"):
            err(problem)
        unique_keys = meta.get("unique_keys")
        if unique_keys is not None:
            columns = meta.get("columns")
            declared = (
                {str(name).casefold() for name in columns} if isinstance(columns, dict) else set()
            )
            if not isinstance(unique_keys, list):
                err("`unique_keys` must be a list of non-empty column lists")
            else:
                seen_keys: set[frozenset[str]] = set()
                for index, key in enumerate(unique_keys, start=1):
                    if not isinstance(key, list) or not key:
                        err(f"`unique_keys[{index}]` must be a non-empty list of column names")
                        continue
                    if any(not isinstance(name, str) for name in key):
                        err(f"`unique_keys[{index}]` contains an undeclared or invalid column")
                        continue
                    names = [name.casefold() for name in key]
                    if any(name not in declared for name in names):
                        err(f"`unique_keys[{index}]` contains an undeclared or invalid column")
                        continue
                    if len(set(names)) != len(names):
                        err(f"`unique_keys[{index}]` repeats a column")
                        continue
                    signature = frozenset(names)
                    if signature in seen_keys:
                        warn(f"`unique_keys[{index}]` duplicates another unique key")
                    seen_keys.add(signature)
        for j in meta.get("joins") or []:
            if not isinstance(j, dict) or "table" not in j or "condition" not in j:
                err("each join needs `table` and `condition` (not `on`: YAML reads it as true)")
            elif graph.get(str(j["table"])) is None or graph.get(str(j["table"])).type != "table":
                err(f"join target `{j['table']}` is not a table node")
        for f in meta.get("mandatory_filters") or []:
            if not isinstance(f, dict) or not {"column", "sql"} <= set(f):
                err("each mandatory filter needs `column` and `sql`")
    if node.type == "sql-pattern":
        blocks = node.sql_blocks()
        if not blocks:
            err("sql-pattern has no ```sql block")
        from spa.sql.contract import check_contract

        for i, sql in enumerate(blocks):
            try:
                res = check_contract(sql, graph, dialect=dialect)
            except UnsafeSQLError as e:
                err(f"sql block {i + 1} is not read-only: {e}")
                continue
            for e in res.errors:
                err(f"sql block {i + 1}: {e}")
            for w in res.warnings:
                warn(f"sql block {i + 1}: {w}")

    for heading in TYPE_HEADINGS.get(node.type, ()):
        if heading not in node.body:
            warn(f"missing heading `{heading}`")
    n_lines = node.body.count("\n") + 1
    if n_lines > MAX_LINES:
        warn(f"{n_lines} lines; split nodes longer than {MAX_LINES}")
    return out


def validate(
    root: Path | None = None,
    files: list[Path] | None = None,
    dialect: str | None = None,
) -> Report:
    graph = load_graph(root)
    if dialect is None:
        from spa.sql.backends import configured_dialect

        dialect = configured_dialect()
    report = Report(n_nodes=len(graph.nodes))
    for path, msg in graph.errors:
        report.issues.append(Issue(path, msg, "error"))
    targets = graph.nodes.values()
    if files:
        wanted = {Path(f).resolve() for f in files}
        targets = [n for n in targets if n.path.resolve() in wanted]
    for node in targets:
        report.issues += check_node(node, graph, dialect=dialect)
        report.checked += 1
    by_table: dict[str, list] = {}
    for node in graph.of_type("table"):
        by_table.setdefault(str(node.get("full_name", node.id)).lower(), []).append(node)
    for full_name, nodes in by_table.items():
        if len(nodes) > 1:
            ids = ", ".join(n.id for n in nodes)
            for n in nodes:
                report.issues.append(
                    Issue(
                        n.path,
                        f"table `{full_name}` is documented by several nodes ({ids}); their "
                        "mandatory filters would not combine. Keep one node per table.",
                        "error",
                    )
                )
    return report
