"""Metric, segment, dimension and table registry, built from knowledge graph nodes.

There is no second copy of these definitions in code: the registry is a typed view of the
nodes, so a KG pull request is the only way to change what a metric means.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from spa.kg.loader import Graph, load_graph


@dataclass(frozen=True)
class MetricSpec:
    id: str
    title: str
    table: str
    numerator: str
    denominator: str | None
    volume: str
    unit: str
    direction: str
    valid_range: tuple[float, float]
    typical_range: tuple[float, float] | None
    min_volume: int
    date_column: str
    aliases: tuple[str, ...] = ()

    def in_valid_range(self, value: float) -> bool:
        return self.valid_range[0] <= value <= self.valid_range[1]

    def is_typical(self, value: float) -> bool | None:
        if self.typical_range is None:
            return None
        return self.typical_range[0] <= value <= self.typical_range[1]


@dataclass(frozen=True)
class TableSpec:
    id: str
    full_name: str
    alias: str
    grain: str
    date_column: str
    columns: tuple[str, ...]
    mandatory_filters: tuple[str, ...] = ()
    joins: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class SegmentSpec:
    id: str
    table: str
    filter: str
    aliases: tuple[str, ...] = ()


@dataclass
class Registry:
    metrics: dict[str, MetricSpec] = field(default_factory=dict)
    tables: dict[str, TableSpec] = field(default_factory=dict)
    segments: dict[str, SegmentSpec] = field(default_factory=dict)
    dimensions: dict[str, str] = field(default_factory=dict)  # id -> column expression

    def metric(self, name: str) -> MetricSpec:
        key = name.strip().lower()
        if key in self.metrics:
            return self.metrics[key]
        for m in self.metrics.values():
            if key in m.aliases:
                return m
        raise KeyError(f"Unknown metric {name!r}. Known: {', '.join(sorted(self.metrics))}")


def _pair(v: object) -> tuple[float, float] | None:
    return (float(v[0]), float(v[1])) if isinstance(v, list | tuple) and len(v) == 2 else None


def build_registry(graph: Graph | None = None) -> Registry:
    graph = graph or load_graph()
    reg = Registry()
    for n in graph.of_type("metric"):
        reg.metrics[n.id] = MetricSpec(
            id=n.id,
            title=n.title,
            table=str(n.get("table")),
            numerator=str(n.get("numerator")),
            denominator=n.get("denominator"),
            volume=str(n.get("volume") or "COUNT(*)"),
            unit=str(n.get("unit")),
            direction=str(n.get("direction")),
            valid_range=_pair(n.get("valid_range")) or (float("-inf"), float("inf")),
            typical_range=_pair(n.get("typical_range")),
            min_volume=int(n.get("min_volume") or 0),
            date_column=str(n.get("date_column")),
            aliases=tuple(str(a).lower() for a in n.get("aliases") or []),
        )
    for n in graph.of_type("table"):
        reg.tables[n.id] = TableSpec(
            id=n.id,
            full_name=str(n.get("full_name")),
            alias=str(n.get("alias")),
            grain=str(n.get("grain")),
            date_column=str(n.get("date_column")),
            columns=tuple(str(c) for c in n.get("columns") or {}),
            mandatory_filters=tuple(f["sql"] for f in n.get("mandatory_filters") or []),
            joins=tuple((j["table"], j["condition"]) for j in n.get("joins") or []),
        )
    for n in graph.of_type("segment"):
        reg.segments[n.id] = SegmentSpec(
            n.id,
            str(n.get("table")),
            str(n.get("filter")),
            tuple(str(a).lower() for a in n.get("aliases") or []),
        )
    for n in graph.of_type("dimension"):
        reg.dimensions[n.id] = str(n.get("column"))
    return reg
