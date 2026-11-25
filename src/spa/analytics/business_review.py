"""Weekly business review (WBR) table: metric vs target vs prior period, with ITT bands.

"Intention to target" (ITT) expresses performance against target on a scale where 100 means
exactly on target and more than 100 always means *better than target*, whatever the metric's
direction. Two formulas are used (see the KG node ``itt-method``):

* **ratio** -- for strictly positive targets on a ratio scale (rates, durations):
  ``100 * actual / target`` when higher is better, ``100 * target / actual`` when lower is
  better.
* **difference** -- for score-scale metrics (unit ``score``, such as NPS) and for any target
  that is zero or negative, where a ratio flips sign or divides by zero:
  ``100 + (actual - target)`` when higher is better, ``100 + (target - actual)`` when lower is
  better. The difference is in the metric's points; ``rate`` metrics stored as fractions are
  converted to percentage points first.
* neutral metrics (volume) have no ITT; they get a variance to plan in percent instead.

ITT is classified into bands (default ``on_track`` >= 100, ``at_risk`` >= 95, else
``off_track``). Targets, bands and per-metric formulas are read from
``knowledge_graph/TARGETS.md`` when present; the parser accepts any markdown table with a
``metric`` column and either a ``target`` column (long format, optionally with a ``period`` /
``month`` / ``week`` column) or one column per period (wide format). A table with a ``band``
column and a numeric ``min`` / ``threshold`` / ``itt`` column overrides the default bands, and
a table with a metric column and an ``ITT formula`` column pins the formula per metric. A
missing file is not an error.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from spa.analytics.data_utils import DateLike, last_completed_week, week_start
from spa.analytics.stats import proportion_change

DIRECTIONS = ("higher_better", "lower_better", "neutral")


@dataclass(frozen=True)
class Band:
    """An ITT band: ITT values at or above ``min_itt`` (and below the next band) map here."""

    name: str
    min_itt: float
    color: str = ""


DEFAULT_BANDS: tuple[Band, ...] = (
    Band("on_track", 100.0, "green"),
    Band("at_risk", 95.0, "amber"),
    Band("off_track", -math.inf, "red"),
)


def _finite(x: object) -> bool:
    try:
        return x is not None and math.isfinite(float(x))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


ITT_METHODS = ("ratio", "difference")


def itt_method(
    target: float | None,
    direction: str,
    unit: str | None = None,
    formula: str | None = None,
) -> str | None:
    """Which ITT formula applies: ``"ratio"``, ``"difference"`` or ``None`` (no ITT).

    ``formula`` (from ``TARGETS.md``) wins when given, except that a ratio is never applied to
    a target that is zero or negative. Otherwise score-scale metrics and non-positive targets
    use the difference form and everything else uses the ratio form.
    """
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {DIRECTIONS}")
    if direction == "neutral" or formula == "none":
        return None
    if formula is not None and formula not in ITT_METHODS:
        raise ValueError(f"formula must be one of {ITT_METHODS} or 'none'")
    non_positive = _finite(target) and float(target) <= 0  # type: ignore[arg-type]
    if formula == "difference" or non_positive or unit == "score":
        return "difference"
    return "ratio"


def compute_itt(
    actual: float | None,
    target: float | None,
    direction: str,
    unit: str | None = None,
    formula: str | None = None,
) -> float | None:
    """ITT on a 100-is-on-target scale (see module docstring); ``None`` when undefined.

    Args:
        actual: Period actual.
        target: Period target.
        direction: ``higher_better``, ``lower_better`` or ``neutral``.
        unit: Metric unit from the KG (``rate``, ``score``, ``minutes``, ...). ``score`` selects
            the difference form; ``rate`` differences are taken in percentage points.
        formula: Optional pinned formula (``ratio``, ``difference`` or ``none``).

    Undefined when an input is missing or non-finite, the metric is neutral, or a ratio would
    divide by zero (a lower-is-better actual of zero against a positive target).
    """
    method = itt_method(target, direction, unit, formula)
    if method is None or not _finite(actual) or not _finite(target):
        return None
    a, t = float(actual), float(target)  # type: ignore[arg-type]
    if method == "difference":
        points = (a - t) * (100.0 if unit == "rate" else 1.0)
        return 100.0 + (points if direction == "higher_better" else -points)
    if direction == "higher_better":
        return 100.0 * a / t
    if a <= 0:
        return None
    return 100.0 * t / a


def variance_to_plan(actual: float | None, plan: float | None) -> float | None:
    """Signed fractional distance from plan, ``(actual - plan) / |plan|``; ``None`` if plan is 0."""
    if not _finite(actual) or not _finite(plan) or float(plan) == 0:  # type: ignore[arg-type]
        return None
    return (float(actual) - float(plan)) / abs(float(plan))  # type: ignore[arg-type]


def relative_change(current: float | None, prior: float | None) -> float | None:
    """``(current - prior) / |prior|``: the sign follows the move even for negative priors."""
    return variance_to_plan(current, prior)


def itt_band(itt: float | None, bands: Sequence[Band] = DEFAULT_BANDS) -> Band | None:
    """The band an ITT value falls in (bands are matched from the highest threshold down)."""
    if itt is None or not _finite(itt):
        return None
    for b in sorted(bands, key=lambda x: x.min_itt, reverse=True):
        if itt >= b.min_itt:
            return b
    return None


# ---------------------------------------------------------------------------
# Targets file
# ---------------------------------------------------------------------------


@dataclass
class Targets:
    """Parsed targets.

    Attributes:
        values: ``{metric: {period_label: target}}``; period ``"*"`` means "any period".
        bands: ITT bands (defaults unless the file defines its own).
        formulas: ``{metric: "ratio" | "difference" | "none"}`` pinned by an ITT formula table.
        source: Path the targets came from, or ``None`` when no file was found.
    """

    values: dict[str, dict[str, float]] = field(default_factory=dict)
    bands: tuple[Band, ...] = DEFAULT_BANDS
    formulas: dict[str, str] = field(default_factory=dict)
    source: Path | None = None

    def formula(self, metric: str) -> str | None:
        """Pinned ITT formula for ``metric``, if the targets file states one."""
        return self.formulas.get(_norm_metric(metric))

    def get(self, metric: str, period: str | None = None) -> float | None:
        """Target for ``metric`` in ``period`` (``YYYY-MM`` month labels are typical).

        Falls back from an exact period match to the month of a ``YYYY-MM-DD`` period, then to
        the ``"*"`` (all periods) entry.
        """
        per = self.values.get(_norm_metric(metric))
        if not per:
            return None
        if period is not None:
            for key in (str(period), str(period)[:7]):
                if key in per:
                    return per[key]
        return per.get("*")


_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}


def _norm_metric(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().strip("`*").lower()).strip("_")


def _num(cell: str) -> float | None:
    s = cell.strip().strip("*`").replace(",", "")
    pct = s.endswith("%")
    s = s.rstrip("%").strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return v / 100.0 if pct else v


def _period_label(header: str, year: int | None) -> str | None:
    h = header.strip().strip("*`").lower()
    if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", h):
        return h
    m = re.fullmatch(r"([a-z]{3})[a-z]*\.?(?:\s+(\d{4}))?", h)
    if m and m.group(1) in _MONTHS:
        y = int(m.group(2)) if m.group(2) else year
        return f"{y:04d}-{_MONTHS[m.group(1)]:02d}" if y else m.group(1)
    if h in ("annual", "year", "fy", "all", "*", "default"):
        return "*"
    return None


def _tables(text: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    cur: list[list[str]] = []
    for line in text.splitlines() + [""]:
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            if re.fullmatch(r"\|[\s:\-|]+\|", s):
                continue
            cur.append([c.strip() for c in s.strip("|").split("|")])
        elif cur:
            tables.append(cur)
            cur = []
    return tables


def classify_formula(text: str) -> str | None:
    """Map a written ITT formula ("100 x actual / target", "100 + (actual - target)", "none")
    to ``ratio`` / ``difference`` / ``none``; ``None`` when unrecognised."""
    t = text.lower()
    if re.search(r"\bnone\b|n/a|no itt", t):
        return "none"
    if "/" in t:
        return "ratio"
    if re.search(r"actual\s*-\s*target|target\s*-\s*actual|difference|points", t):
        return "difference"
    return None


def parse_targets(text: str, year: int | None = None) -> Targets:
    """Parse targets and bands from markdown text (see module docstring for accepted shapes)."""
    out = Targets()
    bands: list[Band] = []
    for table in _tables(text):
        header = [h.lower().strip("*` ") for h in table[0]]
        rows = table[1:]
        if any("formula" in h for h in header):
            f_i = next(i for i, h in enumerate(header) if "formula" in h)
            m_i = next((i for i, h in enumerate(header) if "metric" in h), None)
            if m_i is None:
                continue
            for r in rows:
                if len(r) > max(f_i, m_i) and (kind := classify_formula(r[f_i])):
                    out.formulas[_norm_metric(r[m_i])] = kind
            continue
        if any("band" in h for h in header):
            name_i = next(i for i, h in enumerate(header) if "band" in h)
            thr_i = next(
                (
                    i
                    for i, h in enumerate(header)
                    if re.search(r"min|threshold|itt|lower|from", h) and i != name_i
                ),
                None,
            )
            col_i = next((i for i, h in enumerate(header) if "colo" in h), None)
            if thr_i is None:
                continue
            for r in rows:
                if len(r) <= max(name_i, thr_i):
                    continue
                cell = r[thr_i].strip()
                m = re.search(r"-?\d+(\.\d+)?", cell)
                if re.search(r"below|under|else|other|^<", cell, re.I):
                    thr = -math.inf
                elif m:
                    thr = float(m.group(0))
                else:
                    continue
                bands.append(
                    Band(
                        _norm_metric(r[name_i]),
                        thr,
                        r[col_i].strip().lower() if col_i is not None and len(r) > col_i else "",
                    )
                )
            continue
        if not any(h.startswith("metric") for h in header):
            continue
        m_i = next(i for i, h in enumerate(header) if h.startswith("metric"))
        t_i = next((i for i, h in enumerate(header) if h.startswith("target")), None)
        if t_i is not None:
            p_i = next((i for i, h in enumerate(header) if re.match(r"period|month|week", h)), None)
            for r in rows:
                if len(r) <= max(m_i, t_i):
                    continue
                v = _num(r[t_i])
                if v is None:
                    continue
                per = "*"
                if p_i is not None and len(r) > p_i and r[p_i].strip():
                    per = _period_label(r[p_i], year) or r[p_i].strip()
                out.values.setdefault(_norm_metric(r[m_i]), {})[per] = v
        else:
            labels = {i: _period_label(h, year) for i, h in enumerate(table[0]) if i != m_i}
            for r in rows:
                for i, lab in labels.items():
                    if lab is None or i >= len(r):
                        continue
                    v = _num(r[i])
                    if v is not None:
                        out.values.setdefault(_norm_metric(r[m_i]), {})[lab] = v
    if bands:
        if not any(b.min_itt == -math.inf for b in bands):
            bands.append(Band("off_track", -math.inf, "red"))
        out.bands = tuple(sorted(bands, key=lambda b: b.min_itt, reverse=True))
    return out


def default_targets_path() -> Path:
    """``knowledge_graph/TARGETS.md`` under the configured KG root."""
    from spa.paths import KG_ROOT

    return Path(KG_ROOT) / "TARGETS.md"


def load_targets(path: str | Path | None = None, year: int | None = None) -> Targets:
    """Load targets from ``path`` (default: the KG's ``TARGETS.md``); empty if absent."""
    p = Path(path) if path is not None else default_targets_path()
    if not p.exists():
        return Targets()
    t = parse_targets(p.read_text(encoding="utf-8"), year)
    t.source = p
    return t


def load_metric_meta(kg_root: str | Path | None = None) -> dict[str, dict[str, str]]:
    """``{metric_id: {"direction": ..., "unit": ...}}`` from every metric node in the KG."""
    import yaml

    if kg_root is None:
        from spa.paths import KG_ROOT

        kg_root = KG_ROOT
    out: dict[str, dict[str, str]] = {}
    for f in Path(kg_root).rglob("metrics/*.md"):
        if any(part.startswith("_") for part in f.relative_to(kg_root).parts):
            continue
        m = re.match(r"---\n(.*?)\n---", f.read_text(encoding="utf-8"), re.S)
        if not m:
            continue
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            continue
        if fm.get("id"):
            out[str(fm["id"])] = {k: str(fm[k]) for k in ("direction", "unit") if fm.get(k)}
    return out


def load_directions(kg_root: str | Path | None = None) -> dict[str, str]:
    """Read ``direction`` from every metric node's frontmatter in the KG (empty if none)."""
    return {
        k: v["direction"]
        for k, v in load_metric_meta(kg_root).items()
        if v.get("direction") in DIRECTIONS
    }


def load_units(kg_root: str | Path | None = None) -> dict[str, str]:
    """Read ``unit`` from every metric node's frontmatter in the KG (empty if none)."""
    return {k: v["unit"] for k, v in load_metric_meta(kg_root).items() if v.get("unit")}


# ---------------------------------------------------------------------------
# Weekly <-> monthly arithmetic
# ---------------------------------------------------------------------------


def count_target_for_window(
    targets: Targets, metric: str, start: DateLike, end: DateLike
) -> float | None:
    """Plan for a count metric (volume) over ``[start, end]`` from its *monthly* plan.

    Each day gets its month's plan divided by the days in that month, so a week is about 7/30
    of a month and a week spanning two months takes a share of each (``itt-method``). ``None``
    when any month in the window has no plan.
    """
    total = 0.0
    for day in pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="D"):
        monthly = targets.get(metric, day.strftime("%Y-%m"))
        if not _finite(monthly):
            return None
        total += float(monthly) / day.days_in_month  # type: ignore[arg-type]
    return total


def transfer_rate(transferred: float, contacts: float) -> float:
    """Transferred contacts over handled contacts; NaN when there were no contacts."""
    if contacts < 0 or transferred < 0 or transferred > contacts:
        raise ValueError("need 0 <= transferred <= contacts")
    return transferred / contacts if contacts else float("nan")


def monthly_targets_from_weekly(
    weekly: pd.DataFrame,
    week_column: str = "week_start",
    target_column: str = "target",
) -> pd.Series:
    """A month's target is the simple mean of weekly targets whose week *starts* in it.

    Targets are levels, not volumes, so they are not volume-weighted.
    """
    w = weekly[[week_column, target_column]].copy()
    w["month"] = pd.to_datetime(w[week_column]).dt.strftime("%Y-%m")
    return w.groupby("month")[target_column].mean()


def monthly_rate_from_weekly(
    weekly: pd.DataFrame,
    numerator: str,
    denominator: str,
    week_column: str = "week_start",
) -> pd.Series:
    """Monthly *actual* rate from weekly counts: ratio of summed counts per start month.

    Unlike targets, actuals must be pooled (sum of numerators over sum of denominators); a
    simple mean of weekly rates over-weights low-volume weeks.
    """
    w = weekly.copy()
    w["month"] = pd.to_datetime(w[week_column]).dt.strftime("%Y-%m")
    agg = w.groupby("month")[[numerator, denominator]].sum()
    return agg[numerator] / agg[denominator]


# ---------------------------------------------------------------------------
# Review table
# ---------------------------------------------------------------------------


def build_business_review(
    actuals: Mapping[str, float],
    priors: Mapping[str, float] | None = None,
    targets: Mapping[str, float | None] | None = None,
    directions: Mapping[str, str] | None = None,
    bands: Sequence[Band] = DEFAULT_BANDS,
    counts: Mapping[str, tuple[int, int, int, int]] | None = None,
    alpha: float = 0.05,
    units: Mapping[str, str] | None = None,
    formulas: Mapping[str, str] | None = None,
    plan_tolerance: float = 0.10,
) -> pd.DataFrame:
    """One row per metric: actual, prior, change, target, ITT, band and a change verdict.

    Args:
        actuals: Current-period values.
        priors: Prior-period values.
        targets: Target (or plan, for neutral metrics) per metric for the current period.
        directions: ``higher_better`` / ``lower_better`` / ``neutral`` per metric (default
            ``neutral``).
        bands: ITT bands.
        counts: For rate metrics, ``(k_prior, n_prior, k_current, n_current)`` so the change
            gets a significance-tested verdict; other metrics get a direction-only trend.
        alpha: Significance level for ``counts`` tests.
        units: Metric units from the KG; ``score`` selects the difference ITT.
        formulas: Pinned ITT formulas (``ratio`` / ``difference`` / ``none``) per metric.
        plan_tolerance: Neutral metrics further than this fraction from plan are ``off_plan``.

    ``change_pct`` and ``variance_to_plan`` divide by the absolute prior or plan, so their sign
    always follows the direction of the move, including for negative scores.
    """
    priors = priors or {}
    targets = targets or {}
    directions = directions or {}
    counts = counts or {}
    units = units or {}
    formulas = formulas or {}
    rows = []
    for metric, actual in actuals.items():
        direction = directions.get(metric, "neutral")
        prior = priors.get(metric)
        target = targets.get(metric)
        unit = units.get(metric)
        change = actual - prior if _finite(prior) and _finite(actual) else None
        change_pct = relative_change(actual, prior)
        method = itt_method(target, direction, unit, formulas.get(metric))
        itt = compute_itt(actual, target, direction, unit, formulas.get(metric))
        band = itt_band(itt, bands)
        plan_var = variance_to_plan(actual, target) if direction == "neutral" else None
        plan_status = None
        if plan_var is not None:
            plan_status = "off_plan" if abs(plan_var) > plan_tolerance else "within_plan"
        if metric in counts:
            verdict = proportion_change(
                *counts[metric],
                direction=direction,  # type: ignore[arg-type]
                metric=metric,
                alpha=alpha,
            ).verdict
        elif change is None:
            verdict = "no_prior"
        elif change == 0 or direction == "neutral":
            verdict = "flat" if change == 0 else ("up" if change > 0 else "down")
        else:
            good = change > 0 if direction == "higher_better" else change < 0
            verdict = "better" if good else "worse"
        rows.append(
            {
                "metric": metric,
                "direction": direction,
                "actual": actual,
                "prior": prior,
                "change": change,
                "change_pct": change_pct,
                "target": target,
                "gap_to_target": actual - target if _finite(target) and _finite(actual) else None,
                "itt_method": method if itt is not None else None,
                "itt": round(itt, 1) if itt is not None else None,
                "band": band.name if band else None,
                "color": band.color if band else None,
                "variance_to_plan": plan_var,
                "plan_status": plan_status,
                "change_verdict": verdict,
            }
        )
    return pd.DataFrame(rows)


def review_to_markdown(table: pd.DataFrame) -> str:
    """Render :func:`build_business_review` output as a markdown table."""

    def fmt(v: object, pct: bool = False) -> str:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return "-"
        if pct:
            return f"{float(v):+.1%}"  # type: ignore[arg-type]
        return f"{float(v):,.3f}" if isinstance(v, float) else str(v)

    lines = [
        "| Metric | Actual | Prior | Change | Target | ITT | Band | Verdict |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in table.itertuples():
        itt = fmt(r.itt)
        plan_var = getattr(r, "variance_to_plan", None)
        if itt == "-" and plan_var is not None and not pd.isna(plan_var):
            itt = f"{fmt(plan_var, pct=True)} to plan"
        lines.append(
            f"| {r.metric} | {fmt(r.actual)} | {fmt(r.prior)} | "
            f"{fmt(r.change_pct, pct=True)} | {fmt(r.target)} | {itt} | "
            f"{r.band or '-'} | {r.change_verdict} |"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Demo warehouse convenience
# ---------------------------------------------------------------------------

_DEMO_SQL = """
WITH c AS (
  SELECT * FROM contacts WHERE NOT is_test AND contact_date BETWEEN ? AND ?
), s AS (
  SELECT s.* FROM surveys s WHERE s.response_date BETWEEN ? AND ?
)
SELECT
  (SELECT COUNT(*) FROM c) AS contacts,
  (SELECT SUM(CASE WHEN resolved_first_contact THEN 1 ELSE 0 END) FROM c) AS resolved,
  (SELECT SUM(CASE WHEN transferred THEN 1 ELSE 0 END) FROM c) AS transferred,
  (SELECT SUM(handle_seconds) / 60.0 FROM c) AS handle_minutes,
  (SELECT COUNT(*) FROM s) AS surveys,
  (SELECT SUM(CASE WHEN csat_score >= 4 THEN 1 ELSE 0 END) FROM s) AS csat_good,
  (SELECT SUM(CASE WHEN nps_score >= 9 THEN 1 ELSE 0 END)
        - SUM(CASE WHEN nps_score <= 6 THEN 1 ELSE 0 END) FROM s) AS nps_net
"""


def demo_week_counts(db_path: str | Path, start: DateLike) -> dict[str, float]:
    """Raw weekly counts from the synthetic demo warehouse for the week starting ``start``."""
    from spa.sql.duckdb_safe import connect_readonly

    s = week_start(start)
    e = s + pd.Timedelta(days=6).to_pytimedelta()
    con = connect_readonly(db_path)
    try:
        row = con.execute(_DEMO_SQL, [s, e, s, e]).fetchdf().iloc[0]
    finally:
        con.close()
    return {k: float(v) if pd.notna(v) else 0.0 for k, v in row.items()}


def _demo_values(c: Mapping[str, float]) -> dict[str, float]:
    n, m = c["contacts"], c["surveys"]
    nan = float("nan")
    return {
        "contact_volume": n,
        "fcr_rate": c["resolved"] / n if n else nan,
        "transfer_rate": c["transferred"] / n if n else nan,
        "aht_minutes": c["handle_minutes"] / n if n else nan,
        "csat_rate": c["csat_good"] / m if m else nan,
        "nps": 100.0 * c["nps_net"] / m if m else nan,
    }


def demo_weekly_review(
    db_path: str | Path,
    as_of: DateLike,
    targets: Targets | None = None,
    directions: Mapping[str, str] | None = None,
    units: Mapping[str, str] | None = None,
) -> tuple[pd.DataFrame, date]:
    """Build the review for the last complete week before ``as_of`` on the demo warehouse.

    Returns the review table and the week's start date. Count targets (volume) are monthly
    plans and are scaled to the week with :func:`count_target_for_window`.
    """
    start, end = last_completed_week(as_of)
    prior_start = start - pd.Timedelta(days=7).to_pytimedelta()
    cur_c, pri_c = demo_week_counts(db_path, start), demo_week_counts(db_path, prior_start)
    cur, pri = _demo_values(cur_c), _demo_values(pri_c)
    targets = targets if targets is not None else load_targets()
    directions = directions if directions is not None else load_directions()
    units = units if units is not None else load_units()
    period = start.strftime("%Y-%m")
    tgt = {
        m: count_target_for_window(targets, m, start, end)
        if units.get(m) == "count"
        else targets.get(m, period)
        for m in cur
    }
    counts = {}
    for metric, (k, n_key) in {
        "fcr_rate": ("resolved", "contacts"),
        "transfer_rate": ("transferred", "contacts"),
        "csat_rate": ("csat_good", "surveys"),
    }.items():
        counts[metric] = (int(pri_c[k]), int(pri_c[n_key]), int(cur_c[k]), int(cur_c[n_key]))
    formulas = {m: f for m in cur if (f := targets.formula(m))}
    table = build_business_review(
        cur, pri, tgt, directions, targets.bands, counts, units=units, formulas=formulas
    )
    return table, start


__all__ = [
    "DEFAULT_BANDS",
    "ITT_METHODS",
    "Band",
    "Targets",
    "build_business_review",
    "classify_formula",
    "compute_itt",
    "count_target_for_window",
    "default_targets_path",
    "demo_week_counts",
    "demo_weekly_review",
    "itt_band",
    "itt_method",
    "load_directions",
    "load_metric_meta",
    "load_targets",
    "load_units",
    "monthly_rate_from_weekly",
    "monthly_targets_from_weekly",
    "parse_targets",
    "relative_change",
    "review_to_markdown",
    "transfer_rate",
    "variance_to_plan",
]
