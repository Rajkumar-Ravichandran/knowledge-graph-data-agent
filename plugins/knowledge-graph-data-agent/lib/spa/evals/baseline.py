"""Baseline agent: KG resolver plus the SQL builder, no language model.

It answers every standard question deterministically, which makes it the floor an LLM agent
has to beat, and the reference implementation of the agent interface:

    answer(question: str, graph: Graph) -> str | None   # SQL, or None to abstain
"""

from __future__ import annotations

from spa.kg.loader import Graph
from spa.kg.resolve import resolve
from spa.sql.builder import build_metric_sql


def answer(question: str, graph: Graph) -> str | None:
    r = resolve(question, graph)
    if (
        r.tier == 1
        or r.unavailable
        or r.needs_clarification
        or not r.metrics
        or not r.start
        or len(r.segments) > 1
    ):
        return None
    return build_metric_sql(
        graph,
        r.metrics[0],
        r.start,
        r.end,
        segment=r.segments[0] if r.segments else None,
        by=r.dimensions,
        grain=r.grain,
        filters=r.filters,
    )
