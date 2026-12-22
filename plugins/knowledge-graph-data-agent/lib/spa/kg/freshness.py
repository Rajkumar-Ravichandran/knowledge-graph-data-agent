"""Freshness checks for the knowledge graph and anything derived from it.

Three questions, three helpers:

- Has a derived cache (the optional Neo4j graph) fallen behind the markdown? `cache_status`
  compares the newest node file's mtime with the cache's recorded migration timestamp. The
  timestamp is passed in, so this module never needs a database driver.
- Which nodes have not been re-verified in a while? `stale_nodes` reads `last_verified`.
- Which findings are old enough that they should stop being treated as current?
  `stale_findings` reads a finding's `date` and `status`.

It also probes warehouse tables (`probe_tables`) so maintainers can compare what a table node
documents with what the warehouse actually holds. The connection is injected.

`set_frontmatter_field` rewrites one scalar frontmatter key in place, line by line, so tooling
can update a node without reformatting the rest of its YAML.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from spa.errors import UnsafeSQLError
from spa.kg.loader import Graph, Node, iter_node_files
from spa.paths import KG_ROOT
from spa.sql.guard import check_read_only, quote_identifier

CACHE_GRACE_SECONDS = 120
NODE_STALE_DAYS = 180
FINDING_STALE_DAYS = 90
REFRESH_BUDGET_DAYS = {"hourly": (1, 2), "daily": (2, 7), "weekly": (9, 21), "monthly": (35, 70)}
DEFAULT_REFRESH_BUDGET = (2, 7)

_FM_BLOCK = re.compile(r"\A(---\s*\n)(.*?)(\n---\s*(?:\n|\Z))", re.S)


def as_date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if value is None:
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def humanize(seconds: float) -> str:
    seconds = abs(seconds)
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds / size:.1f}{unit}"
    return f"{seconds:.0f}s"


# --------------------------------------------------------------------------- derived caches


def newest_markdown(kg_root: Path | None = None) -> tuple[float, Path | None]:
    """mtime and path of the most recently modified node file (0.0, None if there are none)."""
    root = Path(kg_root or KG_ROOT)
    newest: tuple[float, Path | None] = (0.0, None)
    if not root.exists():
        return newest
    for path in iter_node_files(root):
        mtime = path.stat().st_mtime
        if mtime > newest[0]:
            newest = (mtime, path)
    return newest


def parse_timestamp(value: str | float | int | None) -> float | None:
    """Epoch seconds from an ISO-8601 string or a number. Naive timestamps are read as UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return float(value)
    text = str(value).strip().replace("Z", "+00:00")
    try:
        stamp = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return stamp.timestamp()


def cache_status(
    migrated_at: str | float | None,
    kg_root: Path | None = None,
    grace_seconds: int = CACHE_GRACE_SECONDS,
) -> dict[str, Any]:
    """Compare a cache's migration time with the newest markdown node.

    Returns a dict with `status` in {"fresh", "stale", "unknown", "empty"} plus details. A cache
    that never recorded a timestamp is "unknown" (treat as stale when deciding to rebuild).
    """
    mtime, newest = newest_markdown(kg_root)
    if newest is None:
        return {"status": "empty", "detail": "no node files found"}
    stamp = parse_timestamp(migrated_at)
    out: dict[str, Any] = {"newest_file": str(newest), "newest_mtime": mtime}
    if stamp is None:
        return {**out, "status": "unknown", "detail": "cache has no migration timestamp"}
    lag = mtime - stamp
    out["lag_seconds"] = lag
    if lag > grace_seconds:
        return {**out, "status": "stale", "detail": f"markdown is {humanize(lag)} newer"}
    return {**out, "status": "fresh", "detail": "cache is current"}


# --------------------------------------------------------------------------- node staleness


@dataclass
class StaleNode:
    id: str
    type: str
    path: Path
    days: int | None
    reason: str


def stale_nodes(
    graph: Graph, today: dt.date | None = None, days: int = NODE_STALE_DAYS
) -> list[StaleNode]:
    today = today or dt.date.today()
    out = []
    for node in sorted(graph.nodes.values(), key=lambda n: n.id):
        verified = as_date(node.get("last_verified"))
        if verified is None:
            out.append(StaleNode(node.id, node.type, node.path, None, "no valid last_verified"))
        elif (age := (today - verified).days) > days:
            out.append(StaleNode(node.id, node.type, node.path, age, f"verified {age} days ago"))
    return out


def stale_findings(
    graph: Graph, today: dt.date | None = None, days: int = FINDING_STALE_DAYS
) -> list[StaleNode]:
    """Active findings whose `date` is more than `days` old."""
    today = today or dt.date.today()
    out = []
    for node in graph.of_type("finding"):
        if str(node.get("status", "")) != "active":
            continue
        when = as_date(node.get("date"))
        if when is None:
            continue
        age = (today - when).days
        if age > days:
            out.append(StaleNode(node.id, node.type, node.path, age, f"dated {age} days ago"))
    return out


# --------------------------------------------------------------------------- frontmatter edits


def set_frontmatter_field(text: str, key: str, value: str) -> tuple[str, bool]:
    """Set a top-level scalar `key: value` in the frontmatter. Returns (new_text, changed).

    Replaces an existing top-level line for `key` or appends one at the end of the block. Other
    lines, comments and ordering are untouched.
    """
    m = _FM_BLOCK.match(text)
    if not m:
        raise ValueError("text has no YAML frontmatter")
    lines = m.group(2).split("\n")
    line_re = re.compile(rf"^{re.escape(key)}\s*:(.*)$")
    new_line = f"{key}: {value}"
    for i, line in enumerate(lines):
        if line_re.match(line):
            if line.rstrip() == new_line:
                return text, False
            lines[i] = new_line
            break
    else:
        lines.append(new_line)
    block = m.group(1) + "\n".join(lines) + m.group(3)
    return block + text[m.end() :], True


# --------------------------------------------------------------------------- warehouse probes


@dataclass
class TableProbe:
    id: str
    full_name: str
    refresh: str
    max_date: dt.date | None = None
    rows: int | None = None
    days_stale: int | None = None
    status: str = "unknown"  # ok | warn | critical | error | unknown | untracked
    missing_columns: list[str] = field(default_factory=list)
    undocumented_columns: list[str] = field(default_factory=list)
    warning: str = ""
    error: str = ""


QueryFn = Callable[[str], list[tuple]]


def _bare_column(expr: str) -> str:
    return expr.split(".")[-1].strip().strip('"`')


def mandatory_where(node: Node) -> str:
    """Mandatory filters rewritten without the table alias, for a single-table probe."""
    alias = str(node.get("alias", ""))
    clauses = []
    for f in node.get("mandatory_filters") or []:
        sql = str(f.get("sql", "")) if isinstance(f, dict) else ""
        if alias:
            sql = re.sub(rf"\b{re.escape(alias)}\.", "", sql)
        if sql:
            clauses.append(f"({sql})")
    return " AND ".join(clauses)


def freshness_column(node: Node) -> str:
    """The column whose newest value shows the table is loading: `freshness_column` when set,
    else `date_column`. `freshness_column: none` opts a table out (a dimension whose dates,
    such as a hire date, stop moving even though the table is current). "" when untracked."""
    value = node.get("freshness_column", node.get("date_column", ""))
    if value is False or value is None or str(value).strip().lower() in {"", "none"}:
        return ""
    return _bare_column(str(value))


def probe_sql(node: Node, dialect: str = "duckdb") -> str:
    """The row-count/newest-date probe for one table node, built from validated parts only.

    Raises UnsafeSQLError when a KG field is not a plain identifier or the mandatory filters
    are not single predicates, so a hostile node is reported instead of executed.
    """
    from spa.kg.validate import table_field_errors

    if problems := table_field_errors(node.meta):
        raise UnsafeSQLError("; ".join(problems))
    table = quote_identifier(str(node.get("full_name", node.id)))
    date_col = freshness_column(node)
    newest = f"MAX({quote_identifier(date_col)})" if date_col else "NULL"
    sql = f"SELECT COUNT(*), {newest} FROM {table}"
    if where := mandatory_where(node):
        sql += f" WHERE {where}"
    check_read_only(sql, dialect)
    return sql


def probe_tables(
    graph: Graph,
    query: QueryFn,
    columns_of: Callable[[str], list[str]] | None = None,
    today: dt.date | None = None,
    tables: Iterable[str] | None = None,
) -> list[TableProbe]:
    """Row count, newest date and column drift for each table node.

    `query(sql)` returns rows as tuples; `columns_of(full_name)` returns the warehouse's column
    names. Both come from the caller, so this works with any DB-API-like connection.
    """
    today = today or dt.date.today()
    wanted = set(tables) if tables else None
    out = []
    for node in graph.of_type("table"):
        if wanted and node.id not in wanted:
            continue
        full_name = str(node.get("full_name", node.id))
        refresh = str(node.get("refresh", "daily"))
        probe = TableProbe(node.id, full_name, refresh)
        try:
            sql = probe_sql(node)
        except UnsafeSQLError as e:
            probe.status, probe.error = "error", f"refusing to probe: {e}"
            out.append(probe)
            continue
        try:
            rows = query(sql)
            count, newest = rows[0] if rows else (0, None)
            probe.rows = int(count or 0)
            probe.max_date = as_date(newest)
        except Exception as e:  # driver messages may include connection details
            probe.status, probe.error = "error", f"warehouse query failed ({type(e).__name__})"
            out.append(probe)
            continue
        if not freshness_column(node):
            probe.status = "untracked"
        elif probe.max_date is None:
            probe.status = "warn"
            probe.warning = (
                "tracked table has no rows; freshness cannot be determined"
                if probe.rows == 0
                else "tracked table has no valid freshness date; freshness cannot be determined"
            )
        elif probe.max_date is not None:
            probe.days_stale = (today - probe.max_date).days
            warn, critical = REFRESH_BUDGET_DAYS.get(refresh, DEFAULT_REFRESH_BUDGET)
            if probe.days_stale > critical:
                probe.status = "critical"
            elif probe.days_stale > warn:
                probe.status = "warn"
            else:
                probe.status = "ok"
        if columns_of is not None:
            try:
                actual = {c.lower() for c in columns_of(full_name)}
                documented = {str(c).lower() for c in (node.get("columns") or {})}
                probe.missing_columns = sorted(documented - actual)
                probe.undocumented_columns = sorted(actual - documented)
            except Exception as e:
                probe.error = f"column listing failed ({type(e).__name__})"
        out.append(probe)
    return out


def duckdb_probe_fns(db_path: Path) -> tuple[QueryFn, Callable[[str], list[str]], Callable]:
    """(query, columns_of, close) over a locked-down read-only DuckDB connection. Every
    statement passes the read-only guard (one SELECT, no file or table functions) first."""
    from spa.sql.duckdb_safe import connect_readonly

    con = connect_readonly(db_path)

    def query(sql: str) -> list[tuple]:
        check_read_only(sql)
        return con.execute(sql).fetchall()

    def columns_of(full_name: str) -> list[str]:
        sql = f"SELECT * FROM {quote_identifier(full_name)} LIMIT 0"
        check_read_only(sql)
        return [d[0] for d in con.execute(sql).description]

    return query, columns_of, con.close
