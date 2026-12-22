"""Build metric SQL from knowledge graph nodes: no hand-written SQL for standard questions.

The builder reads the metric's expression, the segment's filter and each dimension's column
from their nodes, finds a join path between the tables they live on, and adds every joined
table's mandatory filters. Because the SQL is generated from the same nodes the contract
checks, generated queries always pass the contract.
"""

from __future__ import annotations

import datetime as dt
from collections import deque
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from spa import periods
from spa.errors import ResolutionError
from spa.kg.loader import Graph, Node

GRAINS = set(periods.GRAINS)


@dataclass(frozen=True)
class JoinStep:
    table: Node
    on: str


def _join_edges(graph: Graph) -> dict[str, list[tuple[str, str]]]:
    edges: dict[str, list[tuple[str, str]]] = {}
    deprecated = {n.id for n in graph.of_type("table") if n.deprecated}
    for node in graph.of_type("table"):
        if node.deprecated:
            continue
        for j in node.get("joins") or []:
            if j["table"] in deprecated:
                continue
            edges.setdefault(node.id, []).append((j["table"], j["condition"]))
            edges.setdefault(j["table"], []).append((node.id, j["condition"]))
    return edges


def join_path(graph: Graph, base: str, targets: set[str]) -> list[JoinStep]:
    """Shortest joins from `base` that reach every target table (breadth-first)."""
    edges = _join_edges(graph)
    parent: dict[str, tuple[str, str] | None] = {base: None}
    queue = deque([base])
    while queue:
        cur = queue.popleft()
        for nxt, on in edges.get(cur, []):
            if nxt not in parent:
                parent[nxt] = (cur, on)
                queue.append(nxt)
    steps: list[JoinStep] = []
    added = {base}
    for target in sorted(targets - {base}):
        if target not in parent:
            raise ResolutionError(f"No join path from {base} to {target} in the knowledge graph.")
        chain = []
        node = target
        while parent[node] is not None:
            prev, on = parent[node]
            chain.append((node, on))
            node = prev
        for table_id, on in reversed(chain):
            if table_id not in added:
                steps.append(JoinStep(graph.require(table_id, "table"), on))
                added.add(table_id)
    return steps


def _as_conjunct(term: str) -> str:
    """Parenthesise a WHERE term unless it is already a single AND-safe expression."""
    try:
        parsed = sqlglot.parse_one(term)
    except sqlglot.errors.ParseError:
        return f"({term})"
    if isinstance(parsed, exp.Paren) or not any(isinstance(n, exp.Or) for n in parsed.walk()):
        return term
    return f"({term})"


def _iso_date(value: str, label: str) -> str:
    try:
        return dt.date.fromisoformat(str(value)).isoformat()
    except ValueError as e:
        raise ResolutionError(f"{label} must be a YYYY-MM-DD date, got {value!r}") from e


def _active(graph: Graph, node_id: str, node_type: str) -> Node:
    node = graph.require(node_id, node_type)
    if node.deprecated:
        raise ResolutionError(
            f"{node_type} `{node_id}` is deprecated in the knowledge graph; use its replacement."
        )
    return node


def build_metric_sql(
    graph: Graph,
    metric: str,
    start: str,
    end: str,
    segment: str | None = None,
    by: tuple[str, ...] | list[str] = (),
    grain: str | None = None,
    components: bool = False,
    filters: dict[str, str] | None = None,
    partial_periods: bool = False,
    notes: list[str] | None = None,
) -> str:
    """SQL for one metric over [start, end], optionally filtered to a segment, grouped by
    dimensions and/or a time grain. `filters` maps dimension ids to one value each.
    `components` adds numerator, denominator and volume columns for rate/mix decomposition.

    With a grain, the window is clipped to whole periods (weeks per `spa.periods`) so the
    first and last buckets are not partial; `partial_periods=True` keeps the window as given
    and adds a `days_in_period` column instead. Either way a sentence describing what was done
    is appended to `notes` when a list is passed."""
    start, end = _iso_date(start, "start"), _iso_date(end, "end")
    if start > end:
        raise ResolutionError(f"start {start} is after end {end}")
    m = _active(graph, metric, "metric")
    base = _active(graph, m.get("table"), "table")
    seg = _active(graph, segment, "segment") if segment else None
    dims = [_active(graph, d, "dimension") for d in by]
    filter_dims = [(_active(graph, d, "dimension"), v) for d, v in (filters or {}).items()]
    if grain and grain not in GRAINS:
        raise ResolutionError(f"Unknown grain {grain!r}; use one of {sorted(GRAINS)}.")
    if grain and grain != "day" and not partial_periods:
        window = periods.complete_period_window(start, end, grain)
        if window is None:
            raise ResolutionError(
                f"{start} to {end} holds no complete {grain}; widen the window or allow "
                "partial periods."
            )
        clipped = (window[0].isoformat(), window[1].isoformat())
        if clipped != (start, end) and notes is not None:
            notes.append(
                f"Window clipped to complete {grain}s: {clipped[0]} to {clipped[1]} "
                f"(asked for {start} to {end})."
            )
        start, end = clipped
    elif grain and grain != "day" and notes is not None:
        partial = periods.complete_period_window(start, end, grain) != (
            dt.date.fromisoformat(start),
            dt.date.fromisoformat(end),
        )
        if partial:
            notes.append(
                f"The first and/or last {grain} is partial; compare per-day values using "
                "`days_in_period`, not totals."
            )

    needed = {d.get("table") for d in [*dims, *(f for f, _ in filter_dims)]}
    if seg:
        needed.add(seg.get("table"))
    joins = join_path(graph, base.id, needed)

    select, group = [], []
    date_col = m.get("date_column")
    if grain:
        trunc = periods.period_trunc_sql(grain, date_col)
        select.append(f"{trunc} AS period")
    for d in dims:
        select.append(f"{d.get('column')} AS {d.id}")
    group = list(range(1, len(select) + 1))

    num, den = m.get("numerator"), m.get("denominator")
    vol = m.get("volume") or "COUNT(*)"
    value = f"({num}) * 1.0 / NULLIF({den}, 0)" if den else f"{num}"
    select.append(f"{value} AS {m.id}")
    select.append(f"{vol} AS volume")
    if components:
        select.append(f"{num} AS numerator")
        select.append(f"{den or vol} AS denominator")
    end_excl = (dt.date.fromisoformat(end) + dt.timedelta(days=1)).isoformat()
    if grain and grain != "day" and partial_periods:
        step = {"week": "7 DAY", "month": "1 MONTH", "quarter": "3 MONTH", "year": "1 YEAR"}[grain]
        select.append(
            f"MIN(date_diff('day', GREATEST(CAST({trunc} AS DATE), DATE '{start}'), "
            f"LEAST(CAST({trunc} + INTERVAL {step} AS DATE), DATE '{end_excl}'))) "
            "AS days_in_period"
        )

    # Half-open on the day after `end`, so a TIMESTAMP date column keeps the whole last day.
    where = [
        f"{date_col} >= DATE '{start}'",
        f"{date_col} < DATE '{end_excl}'",
    ]
    for table in [base, *[j.table for j in joins]]:
        for f in table.get("mandatory_filters") or []:
            where.append(f["sql"])
    if seg:
        where.append(f"({seg.get('filter')})")
    # Every term is a separate top-level AND conjunct; a term that contains OR is parenthesised
    # so it can never swallow the mandatory filters.
    where = [_as_conjunct(w) for w in where]
    for d, value in filter_dims:
        allowed = [str(v) for v in d.get("values") or []]
        if allowed and str(value) not in allowed:
            raise ResolutionError(f"{value!r} is not a value of {d.id}; known: {allowed}")
        safe = str(value).replace("'", "''")
        where.append(f"{d.get('column')} = '{safe}'")

    lines = ["SELECT", "  " + ",\n  ".join(select)]
    lines.append(f"FROM {base.get('full_name')} {base.get('alias')}")
    for j in joins:
        lines.append(f"JOIN {j.table.get('full_name')} {j.table.get('alias')} ON {j.on}")
    lines.append("WHERE " + "\n  AND ".join(where))
    if group:
        cols = ", ".join(str(g) for g in group)
        lines.append(f"GROUP BY {cols}")
        lines.append(f"ORDER BY {cols}")
    return "\n".join(lines)
