"""Deterministic root cause analysis for a metric move between two windows.

Pipeline (mirrors the `rca-rate-mix` analysis pattern node):
  1. Overall value in both windows, from daily component rows.
  2. Is it real? Two-proportion z-test for rates; Welch test on daily values otherwise.
  3. Is it data? Overlapping data incidents and a per-day volume drop both raise caveats.
  4. Rate or mix? Decompose by every dimension reachable from the metric's table and rank
     dimensions by how much of the change their largest slice explains.
  5. Drill into the top two dimensions jointly to find the cell that moved.

Every number in the rendered report comes from a query this module ran, and the queries are
kept on the result, so the L1 judge can check grounding.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from spa.analytics.rate_mix import decompose_frames
from spa.analytics.stats import TestResult, two_proportion_z, welch_t
from spa.errors import ResolutionError
from spa.kg.loader import Graph, Node
from spa.sql.builder import build_metric_sql, join_path
from spa.sql.executor import run_sql

Runner = Callable[[str], pd.DataFrame]
VOLUME_DROP = 0.6


@dataclass
class Driver:
    dimension: str
    slice: str
    contribution: float
    explained: float
    mechanism: str  # "rate" | "mix" | "volume"
    score: float = 0.0  # share of the change beyond the slice's volume share; used for ranking


@dataclass
class RCAResult:
    metric: str
    unit: str
    baseline: tuple[str, str]
    current: tuple[str, str]
    base_value: float
    cur_value: float
    base_volume: int
    cur_volume: int
    test: TestResult
    drivers: list[Driver] = field(default_factory=list)
    cell: Driver | None = None
    caveats: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    segment: str | None = None
    filters: dict[str, str] = field(default_factory=dict)
    empty_windows: list[str] = field(default_factory=list)

    @property
    def change(self) -> float:
        return self.cur_value - self.base_value

    @property
    def direction(self) -> str:
        if not self.test.significant:
            return "flat"
        return "up" if self.change > 0 else "down"

    def fmt(self, v: float, delta: bool = False) -> str:
        sign = "+" if delta and v > 0 else ""
        if self.unit == "rate":
            return f"{sign}{v * 100:.1f}{' pts' if delta else '%'}"
        if self.unit == "count":
            return f"{sign}{v:,.0f}" if abs(v) >= 100 else f"{sign}{v:.1f}"
        return f"{sign}{v:.2f}"

    def facts(self) -> dict:
        """Structured facts for the judge: which number is the baseline, current and change."""
        return {
            "metric": self.metric,
            "segment": self.segment or "all",
            "base_value": self.base_value,
            "cur_value": self.cur_value,
            "change": self.change,
            "baseline": list(self.baseline),
            "current": list(self.current),
            "significant": bool(self.test.significant),
            "p_value": float(self.test.p_value),
            "filters": [f"{k}={v}" for k, v in self.filters.items()],
            "empty_windows": list(self.empty_windows),
            "drivers": [
                f"{d.dimension}={d.slice}"
                for d in [*self.drivers, *([self.cell] if self.cell else [])]
            ],
        }

    def canonical(self) -> dict:
        """The deterministic parts of the report, for tamper checks: the Answer's first
        sentence, the whole Evidence section and the SIGNALS section."""
        import re

        md = self.to_markdown()

        def section(name: str) -> str:
            m = re.search(rf"^##[ \t]+{name}[ \t]*$", md, re.M)
            if not m:
                return ""
            rest = md[m.end() :]
            nxt = re.search(r"^##[ \t]", rest, re.M)
            return (rest[: nxt.start()] if nxt else rest).strip()

        answer = section("Answer")
        headline = re.split(r"(?<=[.!?])\s+", answer, maxsplit=1)[0] if answer else ""
        return {
            "headline": headline,
            "answer": answer,
            "evidence": section("Evidence"),
            "method": section("Method"),
            "caveats": section("Caveats"),
            "signals": section("SIGNALS"),
        }

    def evidence_numbers(self) -> list[float]:
        nums = [
            self.base_value,
            self.cur_value,
            self.change,
            float(self.base_volume),
            float(self.cur_volume),
            self.test.statistic,
            self.test.p_value,
        ]
        for d in [*self.drivers, *([self.cell] if self.cell else [])]:
            nums += [d.contribution, d.explained, d.score]
        return [float(x) for x in nums if x == x]

    def _driver_sentence(self, d: Driver) -> str:
        if d.slice.startswith("mix across"):
            return (
                f" The change is a mix effect across {d.dimension}: shifting volume between "
                f"{d.dimension} values explains {d.explained * 100:.0f}% of it, while the "
                f"values themselves barely moved."
            )
        return (
            f" The largest driver is {d.dimension} = {d.slice} "
            f"({d.explained * 100:.0f}% of the change, {d.mechanism} effect)."
        )

    def _display_cell(self, cell: Driver) -> str:
        dimensions = cell.dimension.split("x")
        known = {driver.dimension for driver in self.drivers}
        is_joint = len(dimensions) > 1 and all(part in known for part in dimensions)
        dimension = " × ".join(dimensions) if is_joint else cell.dimension
        slices = cell.slice.split("|")
        if is_joint and len(slices) == len(dimensions):
            return f"{cell.dimension} = {cell.slice} ({dimension}: {' × '.join(slices)})"
        return f"{cell.dimension} = {cell.slice}"

    def _empty_markdown(self, where: str) -> str:
        windows = " and ".join(self.empty_windows)
        caveats = [*self.caveats, "Check the window and filters; the warehouse returned nothing."]
        value = "nan" if "current" in self.empty_windows else f"{self.cur_value:.4f}"
        return (
            f"## Answer\n\n{self.metric} has no data ({where}) in the {windows} window, "
            "so no comparison can be made.\n\n## Evidence\n\n- No rows returned.\n\n"
            "## Method\n\nDaily component query through the query contract.\n\n"
            "## Caveats\n\n" + "".join(f"- {c}\n" for c in caveats) + "\n## SIGNALS\n\n"
            f"SIGNAL | metric={self.metric} | segment={self.segment or 'all'} | "
            f"direction=flat | value={value}\n"
        )

    def to_markdown(self) -> str:
        where = (
            ", ".join(
                [
                    *([self.segment] if self.segment else []),
                    *(f"{k}={v}" for k, v in self.filters.items()),
                ]
            )
            or "all contacts"
        )
        b, c = self.baseline, self.current
        if self.empty_windows:
            return self._empty_markdown(where)
        if not self.test.significant:
            answer = (
                f"{self.metric} moved from {self.fmt(self.base_value)} to "
                f"{self.fmt(self.cur_value)} ({where}), which is within normal variation "
                f"(p = {self.test.p_value:.3f}). No root cause is reported."
            )
        elif self.cell is not None:
            answer = (
                f"{self.metric} went {self.direction} from {self.fmt(self.base_value)} to "
                f"{self.fmt(self.cur_value)} ({where}). The change is concentrated in "
                f"{self._display_cell(self.cell)}, which explains "
                f"{self.cell.explained * 100:.0f}% of it through a {self.cell.mechanism} effect."
            )
        else:
            top = self.drivers[0] if self.drivers else None
            answer = (
                f"{self.metric} went {self.direction} from {self.fmt(self.base_value)} to "
                f"{self.fmt(self.cur_value)} ({where})."
                + (self._driver_sentence(top) if top else "")
            )
        lines = [
            "## Answer",
            "",
            answer,
            "",
            "## Evidence",
            "",
            f"- {self.metric}: {self.fmt(self.base_value)} ({b[0]} to {b[1]}, volume "
            f"{self.base_volume:,}) vs {self.fmt(self.cur_value)} ({c[0]} to {c[1]}, "
            f"volume {self.cur_volume:,}); change {self.fmt(self.change, delta=True)}.",
            f"- Test: {self.test.test}, statistic {self.test.statistic:.3f}, "
            f"p = {self.test.p_value:.4f}.",
        ]
        if self.drivers:
            lines += [
                "",
                "| dimension | top slice | contribution | share of change | "
                "beyond volume share | mechanism |",
                "|---|---|---|---|---|---|",
            ]
            for d in self.drivers:
                lines.append(
                    f"| {d.dimension} | {d.slice} | {self.fmt(d.contribution, delta=True)} "
                    f"| {d.explained * 100:.0f}% | {d.score * 100:.0f}% | {d.mechanism} |"
                )
        if self.cell:
            lines += [
                "",
                f"- Joint drill-down: {self._display_cell(self.cell)} "
                f"contributes {self.fmt(self.cell.contribution, delta=True)} "
                f"({self.cell.explained * 100:.0f}% of the change).",
            ]
        if self.drivers:
            lines += [
                "",
                "Each dimension is decomposed independently. Shares can overlap; do not add them.",
            ]
        lines += [
            "",
            "## Method",
            "",
            f"Rate/mix decomposition (`rca-rate-mix`) over {len(self.drivers)} dimensions, "
            f"{len(self.queries)} read-only queries through the query contract.",
            "",
            "## Caveats",
            "",
        ]
        lines += [f"- {cv}" for cv in self.caveats] or ["- None found in the knowledge graph."]
        lines += [
            "",
            "## SIGNALS",
            "",
            f"SIGNAL | metric={self.metric} | segment={self.segment or 'all'} | "
            f"direction={self.direction} | value={self.cur_value:.4f}",
        ]
        return "\n".join(lines) + "\n"


def volume_contributions(
    baseline: pd.DataFrame, current: pd.DataFrame, days0: int, days1: int
) -> pd.DataFrame:
    """For count metrics: each slice's change in volume per day. Frames have `slice`, `volume`."""
    b = baseline.groupby("slice")["volume"].sum().astype(float) / max(days0, 1)
    c = current.groupby("slice")["volume"].sum().astype(float) / max(days1, 1)
    idx = b.index.union(c.index)
    b, c = b.reindex(idx, fill_value=0.0), c.reindex(idx, fill_value=0.0)
    return pd.DataFrame(
        {"slice": idx, "baseline": b.values, "current": c.values, "total": (c - b).values}
    )


def _days(window: tuple[str, str]) -> int:
    return (dt.date.fromisoformat(window[1]) - dt.date.fromisoformat(window[0])).days + 1


def candidate_dimensions(graph: Graph, metric: Node, exclude: set[str]) -> list[str]:
    out = []
    for d in graph.of_type("dimension"):
        if d.id in exclude:
            continue
        try:
            join_path(graph, metric.get("table"), {d.get("table")})
        except ResolutionError:
            continue
        out.append(d.id)
    return out


def segment_dimensions(graph: Graph, segment: str) -> set[str]:
    """Dimensions a segment pins to one value (`enterprise` is `cu.plan_tier = 'enterprise'`):
    inside the segment they are constant, so they cannot drive anything. A dimension the
    segment only narrows (`IN ('basic', 'pro')`) still varies and stays a candidate."""
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(str(graph.require(segment, "segment").get("filter")))
    except sqlglot.errors.ParseError:
        return set()
    pinned = set()
    for node in tree.walk():
        if isinstance(node, exp.EQ):
            pinned.add(node.left.sql())
        elif isinstance(node, exp.In) and len(node.expressions) == 1:
            pinned.add(node.this.sql())
    return {d.id for d in graph.of_type("dimension") if str(d.get("column")) in pinned}


def _test(unit: str, b: pd.DataFrame, c: pd.DataFrame) -> TestResult:
    if unit == "rate":
        return two_proportion_z(
            int(b["numerator"].sum()),
            int(b["denominator"].sum()),
            int(c["numerator"].sum()),
            int(c["denominator"].sum()),
        )
    if unit == "count":
        return welch_t(b["volume"].to_numpy(), c["volume"].to_numpy())

    def daily(df: pd.DataFrame) -> pd.Series:
        return (df["numerator"] / df["denominator"]).to_numpy()

    return welch_t(daily(b), daily(c))


def _fill_days(df: pd.DataFrame, window: tuple[str, str]) -> pd.DataFrame:
    """Count metrics: one row per calendar day, zero on days without contacts."""
    days = pd.date_range(window[0], window[1], freq="D")
    if df.empty or "period" not in df:
        filled = pd.DataFrame({"period": days})
        for col in ("volume", "numerator", "denominator"):
            filled[col] = 0
        return filled
    out = df.copy()
    out["period"] = pd.to_datetime(out["period"])
    out = out.set_index("period").reindex(days)
    for col in ("volume", "numerator", "denominator"):
        if col in out:
            out[col] = out[col].fillna(0)
    return out.rename_axis("period").reset_index()


def _slices(df: pd.DataFrame, dims: list[str]) -> pd.DataFrame:
    out = df.copy()
    out["slice"] = out[dims].astype(str).agg("|".join, axis=1)
    return out


def run_rca(
    graph: Graph,
    metric: str,
    baseline: tuple[str, str],
    current: tuple[str, str],
    dims: list[str] | None = None,
    segment: str | None = None,
    filters: dict[str, str] | None = None,
    runner: Runner | None = None,
) -> RCAResult:
    m = graph.require(metric, "metric")
    unit = str(m.get("unit"))
    filters = dict(filters or {})
    queries: list[str] = []

    def q(sql: str) -> pd.DataFrame:
        queries.append(sql)
        return runner(sql) if runner else run_sql(sql, graph).df

    def components(
        window: tuple[str, str], by: list[str], grain: str | None = None
    ) -> pd.DataFrame:
        return q(
            build_metric_sql(
                graph,
                metric,
                window[0],
                window[1],
                segment=segment,
                by=by,
                grain=grain,
                components=True,
                filters=filters,
            )
        )

    b_daily, c_daily = components(baseline, [], "day"), components(current, [], "day")
    empty = (
        []
        if unit == "count"
        else [
            label
            for label, df in (("baseline", b_daily), ("current", c_daily))
            if df.empty or float(df["denominator"].sum()) == 0
        ]
    )
    if unit == "count":
        b_daily, c_daily = _fill_days(b_daily, baseline), _fill_days(c_daily, current)

    def overall(df: pd.DataFrame, window: tuple[str, str]) -> float:
        if unit == "count":
            return float(df["volume"].sum()) / _days(window)
        den = float(df["denominator"].sum())
        return float(df["numerator"].sum()) / den if den else 0.0

    result = RCAResult(
        metric=metric,
        unit=unit,
        baseline=baseline,
        current=current,
        base_value=overall(b_daily, baseline),
        cur_value=overall(c_daily, current),
        base_volume=int(b_daily["volume"].sum()),
        cur_volume=int(c_daily["volume"].sum()),
        test=_test(unit, b_daily, c_daily),
        queries=queries,
        segment=segment,
        filters=filters,
        empty_windows=empty,
    )
    # Incidents first: an empty window is often *explained* by one (an ingestion gap).
    for inc in graph.of_type("data-incident"):
        if metric not in (inc.get("affects_metrics") or []):
            continue
        for label, w in (("baseline", baseline), ("current", current)):
            if str(inc.get("start")) <= w[1] and str(inc.get("end")) >= w[0]:
                result.caveats.append(
                    f"Data incident `{inc.id}` overlaps the {label} window: {inc.title}."
                )
    if empty:
        return result
    if unit == "count":
        result.caveats.insert(0, "Count metric: values are per-day averages over each window.")
    b_rate = result.base_volume / _days(baseline)
    c_rate = result.cur_volume / _days(current)
    if unit != "count" and b_rate and c_rate / b_rate < VOLUME_DROP:
        result.caveats.append(
            f"Volume per day fell {100 * (1 - c_rate / b_rate):.0f}%: check for missing data first."
        )
    for node_id in (m.get("min_volume"),):
        if node_id and min(result.base_volume, result.cur_volume) < int(node_id):
            result.caveats.append(f"Volume below the metric's minimum of {node_id}.")

    if not result.test.significant:
        return result

    def drivers_for(by: list[str]) -> Driver | None:
        b = _slices(components(baseline, by), by)
        c = _slices(components(current, by), by)
        name = "x".join(by)
        if unit == "count":
            vc = volume_contributions(b, c, _days(baseline), _days(current))
            change = float(vc["total"].sum())
            if not change:
                return None
            share0 = vc["baseline"] / max(vc["baseline"].sum(), 1e-12)
            excess = vc["total"] - share0 * change
            i = (excess / change).idxmax()  # beyond its share, in the direction of the change
            return Driver(
                name,
                str(vc.loc[i, "slice"]),
                float(vc.loc[i, "total"]),
                float(vc.loc[i, "total"] / change),
                "volume",
                float(excess[i] / change),
            )
        dec = decompose_frames(b, c, method="base")
        if not dec.change:
            return None
        sl = dec.slices
        excess = sl["total_effect"] - sl["w1"] * dec.change
        i = (excess / dec.change).idxmax()  # beyond its share, in the direction of the change
        slice_score = float(excess[i] / dec.change)
        if dec.mix_share >= 0.6 and dec.mix_share > slice_score:
            return Driver(
                name, f"mix across {name}", dec.mix_effect, dec.mix_share, "mix", dec.mix_share
            )
        top = sl.loc[i]
        mechanism = "mix" if abs(top["mix_effect"]) > abs(top["rate_effect"]) else "rate"
        return Driver(
            name,
            str(top["slice"]),
            float(top["total_effect"]),
            float(top["total_effect"] / dec.change),
            mechanism,
            slice_score,
        )

    exclude = set(filters) | (segment_dimensions(graph, segment) if segment else set())
    candidates = dims or candidate_dimensions(graph, m, exclude)
    for d in candidates:
        drv = drivers_for([d])
        if drv:
            result.drivers.append(drv)
    result.drivers.sort(key=lambda d: d.score, reverse=True)
    top = result.drivers[:2]
    if len(top) == 2 and all(d.mechanism != "mix" for d in top):
        cell = drivers_for([top[0].dimension, top[1].dimension])
        if cell and cell.mechanism != "mix" and cell.score > top[0].score:
            result.cell = cell
    return result
