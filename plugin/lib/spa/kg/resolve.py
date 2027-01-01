"""KG resolver: the mandatory gate between a question and any SQL.

Deterministic on purpose. It maps the user's words to node ids through metric and segment
`aliases`, dimension names and values, and lexicon nodes; parses dates and time grain;
classifies the request into a tier; and attaches the caveats the knowledge graph already
knows (open data incidents in the window, prior findings on the metric). An LLM agent reads
the resulting artifact instead of guessing, and asks the user when `needs_clarification`
is set.

Tiers:
  1  definition lookup ("what is FCR?")             -> read the node, no SQL
  2  one metric, optionally one segment or filter    -> one query
  3  breakdown, comparison, review or root cause     -> several queries, decomposition
  4  significance, forecasting or causal estimation  -> statistics on top of tier 3
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass, field

from spa import periods
from spa.kg.loader import Graph, Node

_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        start=1,
    )
}
_MONTHS.update({k[:3]: v for k, v in list(_MONTHS.items())})
_MONTHS["sept"] = 9

_DEFINITION = re.compile(
    r"^\s*(what\s+(is|are|does)|define|definition\s+of|how\s+(is|are)\s+.+\s+(calculated|computed|defined|measured))\b",
    re.I,
)
_TIER4 = re.compile(
    r"\b(significan\w*|statistically|confidence|p-?value|forecast\w*|predict\w*|project(ion|ed)?|causal\w*|(?<!root[\s-])caus(e|es|ed|ing)|effect\s+of|impact\s+of|counterfactual)\b",
    re.I,
)
_TIER3 = re.compile(
    # "drive" asks for drivers in "what drove ..." or "drives the drop", not in "how much
    # deflection did agents drive" (a value question).
    r"\b((?:what|which|who)\s+(?:\w+\s+){0,3}?(?:drove|driv(?:e|es|en))|"
    r"(?:drove|driv(?:e|es))\s+(?:the|this|that|these|those|it)|"
    r"why|root[\s-]+caus\w*|driv(er|ers|ing)|explain|break\s*down|breakdown|compare|comparison|vs\.?|versus|review|across\s+(?:channels?|segments?|groups?|categories|dimensions)|decompos\w*)\b",
    re.I,
)
_GRAIN = [
    (re.compile(r"\b(daily|per\s+day|by\s+day)\b", re.I), "day"),
    (
        re.compile(r"\b(weekly|per\s+week|by\s+week|week\s+over\s+week|wow|trend\w*)\b", re.I),
        "week",
    ),
    (re.compile(r"\b(monthly|per\s+month|by\s+month|month\s+over\s+month|mom)\b", re.I), "month"),
    (re.compile(r"\b(quarterly|per\s+quarter|by\s+quarter)\b", re.I), "quarter"),
]
_ISO = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_ISO_MONTH = re.compile(r"\b(20\d{2})-(0[1-9]|1[0-2])\b(?!-\d)")
_INVALID_ISO_MONTH = re.compile(r"\b(20\d{2})-(\d{2})\b(?!-\d)")
_QUARTER = re.compile(r"\bq(\d+)\s*(\d{4})\b", re.I)
_QUARTER_BETWEEN = re.compile(
    r"\bbetween\s+q([1-4])(?:\s+(20\d{2}))?\s+and\s+q([1-4])(?:\s+(20\d{2}))?\b",
    re.I,
)
_MONTH_YEAR = re.compile(
    r"\b(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{4})\b", re.I
)
_YEAR = re.compile(r"\b(?:in|for|during|of|across|throughout|over)\s+(20\d{2})\b(?!-\d)", re.I)

_TIER4_METHODOLOGY = (
    "causal-dag",
    "causal-analysis-workflow",
    "causal-method-selector",
    "significance-policy",
)


@dataclass
class Resolution:
    question: str
    tier: int
    metrics: list[str] = field(default_factory=list)
    segments: list[str] = field(default_factory=list)
    dimensions: list[str] = field(default_factory=list)
    filters: dict[str, str] = field(default_factory=dict)
    start: str | None = None
    end: str | None = None
    compare_start: str | None = None
    compare_end: str | None = None
    grain: str | None = None
    tables: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    prior_findings: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)
    needs_clarification: list[str] = field(default_factory=list)
    breakdown_values: dict[str, list[str]] = field(default_factory=dict)
    joins: list[str] = field(default_factory=list)
    segment_filters: dict[str, str] = field(default_factory=dict)
    metric_definitions: dict[str, str] = field(default_factory=dict)
    methodology_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_markdown(self) -> str:
        def line(label: str, values: object) -> str:
            if isinstance(values, dict):
                values = ", ".join(f"{k}={v}" for k, v in values.items())
            elif isinstance(values, list):
                values = ", ".join(values)
            return f"- **{label}:** {values or '-'}"

        parts = [
            "# KG resolution",
            "",
            f"> {self.question}",
            "",
            line("Tier", str(self.tier)),
            line("Metrics", self.metrics),
            line("Segments", self.segments),
            line("Dimensions", self.dimensions),
            line("Filters", self.filters),
            line(
                "Compare values",
                {k: " vs ".join(v) for k, v in self.breakdown_values.items()},
            ),
            line("Window", f"{self.start} to {self.end}" if self.start else ""),
            line(
                "Compared with",
                f"{self.compare_start} to {self.compare_end}" if self.compare_start else "",
            ),
            line("Grain", self.grain or ""),
            line("Tables", self.tables),
        ]
        if self.methodology_refs:
            parts += [
                "",
                "## Methodology (Tier 4)",
                "",
                "Read these nodes before the Modeling Brief:",
                "",
                *[f"- `{node_id}`" for node_id in self.methodology_refs],
            ]
        if self.metric_definitions:
            parts += ["", "## Metric definitions", ""]
            parts += [f"- `{m}`: `{expr}`" for m, expr in self.metric_definitions.items()]
        if self.joins:
            parts += ["", "## Join keys", "", *[f"- `{j}`" for j in self.joins]]
        if self.segment_filters:
            parts += ["", "## Segment filters", ""]
            parts += [f"- `{s}`: `{f}`" for s, f in self.segment_filters.items()]
        for title, items in (
            ("Caveats", self.caveats),
            ("Prior findings", self.prior_findings),
            ("Not available in this warehouse", self.unavailable),
            ("Needs clarification", self.needs_clarification),
        ):
            if items:
                parts += ["", f"## {title}", "", *[f"- {i}" for i in items]]
        return "\n".join(parts) + "\n"


def _phrases(node: Node) -> list[str]:
    words = {node.id, node.id.replace("_", " "), node.id.replace("-", " ")}
    words |= {str(a) for a in node.get("aliases") or []}
    if node.type in {"dimension"}:
        words |= {node.id + "s", node.id.replace("_", " ") + "s"}
    return sorted({w.lower() for w in words if w}, key=len, reverse=True)


def _find(text: str, phrase: str) -> re.Match | None:
    return re.search(r"(?<![a-z0-9_])" + re.escape(phrase) + r"(?![a-z0-9_])", text)


def _claim(text: str, phrases: list[str]) -> tuple[bool, str, int]:
    """Match the longest phrase and blank it out so shorter phrases cannot re-match it.
    Returns (matched, remaining text, position of the match)."""
    for p in phrases:
        m = _find(text, p)
        if m:
            blanked = text[: m.start()] + " " * (m.end() - m.start()) + text[m.end() :]
            return True, blanked, m.start()
    return False, text, -1


_COMPARE = re.compile(r"\b(vs\.?|versus|compared\s+(to|with)|against)\b", re.I)


def _utc_today() -> dt.date:
    """Return the UTC calendar date for relative-period defaults."""
    return dt.datetime.now(dt.UTC).date()


def _month_end(y: int, mon: int) -> dt.date:
    return dt.date(y + (mon == 12), mon % 12 + 1, 1) - dt.timedelta(days=1)


def _month_start(month: dt.date, months_back: int = 0) -> dt.date:
    """Return the first day of the month `months_back` months before `month`."""
    index = month.year * 12 + month.month - 1 - months_back
    year, month_index = divmod(index, 12)
    return dt.date(year, month_index + 1, 1)


def _subtract_months(day: dt.date, months_back: int) -> dt.date:
    """Shift a date by calendar months, clamping to the target month's last day."""
    month = _month_start(day, months_back)
    return month.replace(day=min(day.day, _month_end(month.year, month.month).day))


def _windows(
    text: str, as_of: dt.date | None = None
) -> tuple[list[tuple[int, str, str]], list[str]]:
    """Every period named in the text, in order: (position, start, end); plus problems."""
    found: list[tuple[int, str, str]] = []
    problems: list[str] = []
    reference = as_of or _utc_today()
    isos = []
    for m in _ISO.finditer(text):
        try:
            isos.append((m.start(), dt.date.fromisoformat(m.group(1))))
        except ValueError:
            problems.append(f"{m.group(1)} is not a valid date.")
    week_of = re.search(r"\bweek\s+of\b", text, re.I)
    if len(isos) == 1 and week_of:
        pos, d = isos[0]
        first = periods.week_start(d)
        found.append((pos, first.isoformat(), (first + dt.timedelta(days=6)).isoformat()))
    else:
        for k in range(0, len(isos) - 1, 2):
            (pos, a), (_, b) = isos[k], isos[k + 1]
            found.append((pos, min(a, b).isoformat(), max(a, b).isoformat()))
        if len(isos) % 2:
            pos, d = isos[-1]
            found.append((pos, d.isoformat(), d.isoformat()))
    for m in _QUARTER.finditer(text):
        q, y = int(m.group(1)), int(m.group(2))
        if not 1 <= q <= 4:
            problems.append(f"Q{q} {y} is not a valid quarter.")
            continue
        found.append(
            (m.start(), dt.date(y, 3 * q - 2, 1).isoformat(), _month_end(y, 3 * q).isoformat())
        )
    for m in _MONTH_YEAR.finditer(text):
        mon, y = _MONTHS[m.group(1).lower()], int(m.group(2))
        found.append((m.start(), dt.date(y, mon, 1).isoformat(), _month_end(y, mon).isoformat()))
    for m in _ISO_MONTH.finditer(text):
        y, mon = int(m.group(1)), int(m.group(2))
        found.append((m.start(), dt.date(y, mon, 1).isoformat(), _month_end(y, mon).isoformat()))
    for m in _INVALID_ISO_MONTH.finditer(text):
        if not 1 <= int(m.group(2)) <= 12:
            problems.append(f"{m.group(1)}-{m.group(2)} is not a valid month.")
    for m in re.finditer(r"\byesterday\b", text, re.I):
        day = reference - dt.timedelta(days=1)
        found.append((m.start(), day.isoformat(), day.isoformat()))
    for m in re.finditer(r"\b(?:last|previous)\s+month\b", text, re.I):
        end = reference.replace(day=1) - dt.timedelta(days=1)
        start = end.replace(day=1)
        found.append((m.start(), start.isoformat(), end.isoformat()))
    for m in re.finditer(r"\bprevious\s+(\d+)\s+months?\b", text, re.I):
        count = int(m.group(1))
        if not 1 <= count <= 12:
            problems.append("Previous calendar month windows must be between 1 and 12 months.")
            continue
        end = reference.replace(day=1) - dt.timedelta(days=1)
        start = _month_start(end, count - 1)
        found.append((m.start(), start.isoformat(), end.isoformat()))
    for m in re.finditer(r"\b(?:last|past|trailing|rolling)\s+(\d+)\s+months?\b", text, re.I):
        count = int(m.group(1))
        if not 1 <= count <= 12:
            problems.append("Rolling calendar month windows must be between 1 and 12 months.")
            continue
        end = reference
        start = _subtract_months(end, count) + dt.timedelta(days=1)
        found.append((m.start(), start.isoformat(), end.isoformat()))
    for m in re.finditer(r"\b(?:last|previous)\s+week\b", text, re.I):
        end = periods.week_start(reference) - dt.timedelta(days=1)
        start = end - dt.timedelta(days=6)
        found.append((m.start(), start.isoformat(), end.isoformat()))
    for m in re.finditer(r"\b(?:last|previous)\s+quarter\b", text, re.I):
        end = periods.period_start(reference, "quarter") - dt.timedelta(days=1)
        start = periods.period_start(end, "quarter")
        found.append((m.start(), start.isoformat(), end.isoformat()))
    for m in re.finditer(
        r"\b(last|past|previous|trailing|rolling)\s+(\d+)\s+(days?|weeks?)\b", text, re.I
    ):
        count = int(m.group(2)) * (7 if m.group(3).lower().startswith("week") else 1)
        if not 1 <= count <= 366:
            problems.append("Rolling date windows must be between 1 and 366 days.")
            continue
        offset = 1 if m.group(1).lower() == "previous" else 0
        end = reference - dt.timedelta(days=offset)
        start = end - dt.timedelta(days=count - 1)
        found.append((m.start(), start.isoformat(), end.isoformat()))
    for m in re.finditer(r"\bweek[\s-]+to[\s-]+date\b", text, re.I):
        start = periods.week_start(reference)
        found.append((m.start(), start.isoformat(), reference.isoformat()))
    for grain in ("month", "quarter", "year"):
        for m in re.finditer(rf"\b{grain}[\s-]+to[\s-]+date\b", text, re.I):
            start = periods.period_start(reference, grain)
            found.append((m.start(), start.isoformat(), reference.isoformat()))
    if not found and not problems:  # "in 2025-13-01" is a bad date, not the whole of 2025
        for m in _YEAR.finditer(text):
            y = int(m.group(1))
            found.append((m.start(), f"{y}-01-01", f"{y}-12-31"))
    return sorted(found), problems


def _standalone_year_windows(text: str) -> list[tuple[int, str, str]]:
    """Bare years are periods only inside a comparison, avoiding claims elsewhere in prose."""
    return [
        (m.start(), f"{m.group(1)}-01-01", f"{m.group(1)}-12-31")
        for m in re.finditer(r"\b(20\d{2})\b", text)
    ]


def _periods(
    text: str,
    as_of: dt.date | None = None,
) -> tuple[tuple[str | None, str | None], tuple[str | None, str | None], list[str]]:
    """Primary window, comparison window and problems. Two periods joined by "vs" are a
    comparison; otherwise several periods ("from March 2025 to May 2025") form one range."""

    def span(found: list[tuple[int, str, str]]) -> tuple[str, str]:
        return min(f[1] for f in found), max(f[2] for f in found)

    quarter_pair = _QUARTER_BETWEEN.search(text)
    if quarter_pair:
        if _COMPARE.search(text):
            return (
                (None, None),
                (None, None),
                ["More than one comparison is present; specify exactly two periods."],
            )
        first_q, first_year, second_q, second_year = quarter_pair.groups()
        shared_year = first_year or second_year
        if shared_year:
            first_year = first_year or shared_year
            second_year = second_year or shared_year
            first_start = dt.date(int(first_year), 3 * int(first_q) - 2, 1)
            first_end = _month_end(int(first_year), 3 * int(first_q))
            second_start = dt.date(int(second_year), 3 * int(second_q) - 2, 1)
            second_end = _month_end(int(second_year), 3 * int(second_q))
            first = first_start.isoformat(), first_end.isoformat()
            second = second_start.isoformat(), second_end.isoformat()
            if first == second:
                return (
                    (None, None),
                    (None, None),
                    [
                        "Both comparison periods resolve to the same date range; specify distinct periods."
                    ],
                )
            return first, second, []

    cmp = _COMPARE.search(text)
    if cmp:
        left_text, right_text = text[: cmp.start()], text[cmp.end() :]
        left, lp = _windows(left_text, as_of)
        right, rp = _windows(right_text, as_of)
        if not left and not lp:
            left = _standalone_year_windows(left_text)
        if not right and not rp:
            right = _standalone_year_windows(right_text)
        if lp or rp:
            return (None, None), (None, None), lp + rp
        if left and right:
            if span(left) == span(right):
                return (
                    (None, None),
                    (None, None),
                    [
                        "Both comparison periods resolve to the same date range; specify distinct periods."
                    ],
                )
            for period_text, period, other, other_text in (
                (left_text, left, right, right_text),
                (right_text, right, left, left_text),
            ):
                previous = re.search(
                    r"\bprevious\s+(\d+)\s+(days?|weeks?|months?)\b", period_text, re.I
                )
                if previous:
                    unit = previous.group(2).lower()
                    count = int(previous.group(1))
                    if unit.startswith("month") and 1 <= count <= 12:
                        rolling_month_window = re.search(
                            r"\b(?:last|past|trailing|rolling)\s+\d+\s+months?\b",
                            other_text,
                            re.I,
                        )
                        other_start = dt.date.fromisoformat(min(w[1] for w in other))
                        end = other_start - dt.timedelta(days=1)
                        if rolling_month_window:
                            start = _subtract_months(end, count) + dt.timedelta(days=1)
                        else:
                            end = end.replace(day=_month_end(end.year, end.month).day)
                            start = _month_start(end, count - 1)
                        period[:] = [(previous.start(), start.isoformat(), end.isoformat())]
                    else:
                        count *= 7 if unit.startswith("week") else 1
                    if not unit.startswith("month") and 1 <= count <= 366:
                        end = dt.date.fromisoformat(min(w[1] for w in other)) - dt.timedelta(days=1)
                        start = end - dt.timedelta(days=count - 1)
                        period[:] = [(previous.start(), start.isoformat(), end.isoformat())]
            return span(left), span(right), lp + rp
    found, problems = _windows(text, as_of)
    if not found:
        return (None, None), (None, None), problems
    return span(found), (None, None), problems


def _dates(text: str, as_of: dt.date | None = None) -> tuple[str | None, str | None]:
    return _periods(text, as_of)[0]


def _active(graph: Graph, node_type: str) -> list[Node]:
    return [n for n in graph.of_type(node_type) if not n.deprecated]


def resolve(question: str, graph: Graph, as_of: dt.date | None = None) -> Resolution:
    text = question.lower()
    found: dict[str, list[tuple[int, str]]] = {"metric": [], "segment": [], "dimension": []}
    unavailable: list[str] = []
    filters: dict[str, str] = {}
    clarify: list[str] = []
    deprecated_hits: list[str] = []

    for lex in _active(graph, "lexicon"):
        hit, text, pos = _claim(text, _phrases(lex) + [str(lex.get("term", "")).lower()])
        if not hit:
            continue
        means = str(lex.get("means"))
        target = graph.get(means)
        if means == "unavailable" or target is None:
            unavailable.append(f"{lex.get('term')}: see lexicon node `{lex.id}`")
        elif target.deprecated:
            deprecated_hits.append(target.id)
        elif target.type in found:
            found[target.type].append((pos, target.id))

    for kind in ("metric", "segment"):
        for node in _active(graph, kind):
            hit, text, pos = _claim(text, _phrases(node))
            if hit and node.id not in {i for _, i in found[kind]}:
                found[kind].append((pos, node.id))

    dims_by_value: dict[str, list[Node]] = {}
    for dim in _active(graph, "dimension"):
        for value in (str(v) for v in dim.get("values") or []):
            dims_by_value.setdefault(value, []).append(dim)
    lowered = question.lower()
    values_by_dim: dict[str, list[tuple[int, str]]] = {}
    for value in sorted(dims_by_value, key=len, reverse=True):
        hit, text, pos = _claim(text, [value.lower(), value.lower().replace("_", " ")])
        if not hit:
            continue
        candidates = dims_by_value[value]
        if len(candidates) > 1:
            named = [d for d in candidates if any(_find(lowered, p) for p in _phrases(d))]
            candidates = named if len(named) == 1 else candidates
        if len(candidates) == 1:
            values_by_dim.setdefault(candidates[0].id, []).append((pos, value))
        else:
            options = " or ".join(d.id for d in candidates)
            clarify.append(f"'{value}' is a value of {options}; which one is meant?")
    breakdown_values: dict[str, list[str]] = {}
    for dim_id, hits in values_by_dim.items():
        if len(hits) == 1:
            filters[dim_id] = hits[0][1]
        else:
            # "chat vs phone" is a comparison across the dimension, not two filters (the
            # second would silently overwrite the first): break down by it instead.
            breakdown_values[dim_id] = [v for _, v in sorted(hits)]
            found["dimension"].append((min(p for p, _ in hits), dim_id))
    for dim in _active(graph, "dimension"):
        hit, text, pos = _claim(text, _phrases(dim))
        # "chat in the EMEA region" filters on region; it does not ask for a breakdown by it.
        if hit and dim.id not in {i for _, i in found["dimension"]} and dim.id not in filters:
            found["dimension"].append((pos, dim.id))
    for kind in ("metric", "segment", "dimension"):
        for node in graph.of_type(kind):
            if node.deprecated:
                hit, text, _ = _claim(text, _phrases(node))
                if hit:
                    deprecated_hits.append(node.id)

    metrics, segments, dims = (
        [i for _, i in sorted(found[k])] for k in ("metric", "segment", "dimension")
    )
    (start, end), (cmp_start, cmp_end), date_problems = _periods(question, as_of)
    clarify += date_problems
    grain = next((g for pattern, g in _GRAIN if pattern.search(question)), None)

    asks_for_value = bool(filters or segments or dims)
    causal = re.search(r"\bcaus(al\w*|e|es|ed|ing)\b", question, re.I) and _TIER4.search(question)
    if _DEFINITION.search(question) and not start and not asks_for_value and not causal:
        tier = 1
    elif _TIER4.search(question):
        tier = 4
    elif (
        _TIER3.search(question)
        or breakdown_values
        or cmp_start
        or len(segments) > 1
        or len(dims) > 1
        or len(metrics) > 2
    ):
        tier = 3
    else:
        tier = 2

    tables: list[str] = []
    for node_id in [*metrics, *segments, *dims, *filters]:
        t = graph.get(node_id).get("table")
        if t and t not in tables:
            tables.append(t)
    joins: list[str] = []
    if metrics:
        from spa.sql.builder import join_path

        base = graph.get(metrics[0]).get("table")
        try:
            for step in join_path(graph, base, set(tables)):
                joins.append(
                    f"{step.table.get('full_name')} {step.table.get('alias')} ON {step.on}"
                )
                if step.table.id not in tables:
                    tables.append(step.table.id)
        except Exception:  # an unreachable table is reported when the SQL is built
            pass

    res = Resolution(
        question=question,
        tier=tier,
        metrics=metrics,
        segments=segments,
        dimensions=dims,
        filters=filters,
        start=start,
        end=end,
        compare_start=cmp_start,
        compare_end=cmp_end,
        grain=grain,
        tables=tables,
        unavailable=unavailable,
        joins=joins,
        segment_filters={s: str(graph.get(s).get("filter")) for s in segments},
        metric_definitions={m: _definition(graph.get(m)) for m in metrics},
        breakdown_values=breakdown_values,
        methodology_refs=list(_TIER4_METHODOLOGY) if tier >= 4 else [],
    )
    _attach_context(res, graph)
    for dim_id, values in breakdown_values.items():
        res.caveats.append(
            f"Several {dim_id} values named ({', '.join(values)}): broken down by {dim_id}; "
            f"compare the {' and '.join(values)} rows."
        )
    for node_id in dict.fromkeys(deprecated_hits):
        res.needs_clarification.append(
            f"`{node_id}` is deprecated in the knowledge graph; which current node is meant?"
        )
    if not metrics and not unavailable and not deprecated_hits:
        if tier == 1:
            res.needs_clarification.append(
                "Which metric or term do you mean? The knowledge graph has no matching definition."
            )
        else:
            res.needs_clarification.append("Which metric? None of the words matched a metric node.")
    if tier >= 2 and metrics and not start and not date_problems:
        res.needs_clarification.append("Which period? No date range was given.")
    if tier == 2 and len(metrics) > 1:
        res.needs_clarification.append(
            f"Several metrics matched ({', '.join(metrics)}); which one is the question about?"
        )
    res.needs_clarification += clarify
    return res


def _definition(metric: Node) -> str:
    num, den = metric.get("numerator"), metric.get("denominator")
    return f"({num}) / ({den})" if den else str(num)


def _overlaps(a0: str, a1: str, b0: object, b1: object) -> bool:
    return str(b0) <= a1 and str(b1) >= a0


def _attach_context(res: Resolution, graph: Graph) -> None:
    for table_id in res.tables:
        for f in graph.require(table_id).get("mandatory_filters") or []:
            res.caveats.append(f"Mandatory filter on {table_id}: `{f['sql']}`")
    for inc in graph.of_type("data-incident"):
        affects = set(inc.get("affects_metrics") or [])
        if not affects & set(res.metrics):
            continue
        if res.start and not _overlaps(res.start, res.end, inc.get("start"), inc.get("end")):
            continue
        res.caveats.append(
            f"Data incident `{inc.id}` ({inc.get('start')} to {inc.get('end')}, "
            f"{inc.get('status')}): {inc.title}"
        )
    for f in graph.of_type("finding"):
        if f.get("status") == "active" and set(f.get("metrics") or []) & set(res.metrics):
            res.prior_findings.append(f"`{f.id}` ({f.get('date')}): {f.title}")
