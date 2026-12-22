"""Data-quality detectors to run before trusting a number.

Each detector takes a pandas DataFrame (or a value) and returns a :class:`CheckResult` with a
``pass`` / ``warn`` / ``fail`` status and a one-line detail an agent can quote. Checks never
modify their inputs. :func:`freshness_from_sql` and :func:`run_table_checks` accept any
``run_sql(sql) -> DataFrame`` callable, so they work with the project's read-only executor or a
plain DuckDB connection. For a table documented in the knowledge graph they read it under its
KG alias with every ``mandatory_filters`` predicate applied, so the SQL passes the query
contract and the checks see the same rows an analysis would.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from numbers import Integral, Real
from typing import Any, Literal

import numpy as np
import pandas as pd

Status = Literal["pass", "warn", "fail"]
RunSql = Callable[[str], pd.DataFrame]

DEFAULT_TEST_PATTERNS = (
    r"\btest\b",
    r"\bdummy\b",
    r"\bqa[_-]",
    r"@example\.(?:com|org|net)$",
    r"^zz+",
    r"\bsandbox\b",
)
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


@dataclass
class CheckResult:
    """Outcome of one data-quality check.

    Attributes:
        check: Check name.
        status: ``pass``, ``warn`` or ``fail``.
        detail: One-line human-readable explanation.
        value: The measured quantity (staleness days, null rate, duplicate count, ...).
        data: Optional supporting rows (offending keys, anomalous dates, ...).
    """

    check: str
    status: Status
    detail: str
    value: Any = None
    data: pd.DataFrame | None = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        return self.status == "pass"


@dataclass
class DataQualityReport:
    """A set of check results with an overall status (the worst individual status)."""

    results: list[CheckResult]

    @property
    def status(self) -> Status:
        if any(r.status == "fail" for r in self.results):
            return "fail"
        if any(r.status == "warn" for r in self.results):
            return "warn"
        return "pass"

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"check": r.check, "status": r.status, "value": r.value, "detail": r.detail}
                for r in self.results
            ]
        )

    def to_markdown(self) -> str:
        lines = ["| Check | Status | Detail |", "|---|---|---|"]
        lines += [f"| {r.check} | {r.status} | {r.detail} |" for r in self.results]
        return "\n".join(lines)


def _ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"unsafe identifier {name!r}")
    return name


def _validate_rate(value: float, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not math.isfinite(value)
        or value < 0
        or value > 1
    ):
        raise ValueError(f"{name} must be a finite number between 0 and 1")
    return float(value)


def _source(table: str, graph: Any | None) -> tuple[str, str, str]:
    """``(FROM clause, WHERE clause or "", column prefix)`` for ``table``: the KG's alias and
    mandatory filters when the table is documented, the bare table otherwise."""
    name = _ident(table)
    if graph is None:
        from spa.kg.loader import load_graph

        graph = load_graph()
    from spa.sql.contract import table_index

    index = table_index(graph)
    node = index.get(name.lower()) or next((n for n in index.values() if n.id == name), None)
    if node is None:
        return name, "", ""
    alias = str(node.get("alias") or "")
    filters = [str(f["sql"]) for f in node.get("mandatory_filters") or []]
    # Each KG predicate is an independent mandatory condition. Group it before joining so
    # embedded ORs cannot change precedence and weaken a later predicate.
    where = " WHERE " + " AND ".join(f"({predicate})" for predicate in filters) if filters else ""
    frm = f"{node.get('full_name', name)} {alias}".strip()
    return frm, where, f"{alias}." if alias else ""


# ---------------------------------------------------------------------------
# Freshness
# ---------------------------------------------------------------------------


def check_freshness(
    max_date: date | str | pd.Timestamp | None,
    as_of: date | str | pd.Timestamp,
    expected_lag_days: int = 1,
    warn_after_days: int | None = None,
    name: str = "freshness",
) -> CheckResult:
    """Compare the latest loaded date with ``as_of``.

    Args:
        max_date: Latest date present in the data (``None`` when the table is empty).
        as_of: Reference date (usually today).
        expected_lag_days: Normal load delay; up to this many days stale passes.
        warn_after_days: Staleness above which the check fails; between ``expected_lag_days``
            and this value it warns. Defaults to ``2 * expected_lag_days + 1``.
        name: Label for the result.
    """
    if (
        max_date is None
        or (isinstance(max_date, float) and np.isnan(max_date))
        or pd.isna(max_date)
    ):
        return CheckResult(name, "fail", "no rows / no maximum date found", None)
    stale = (pd.Timestamp(as_of).normalize() - pd.Timestamp(max_date).normalize()).days
    fail_after = warn_after_days if warn_after_days is not None else 2 * expected_lag_days + 1
    if stale < 0:
        return CheckResult(
            name,
            "warn",
            f"latest date {pd.Timestamp(max_date).date()} is in the "
            f"future relative to {pd.Timestamp(as_of).date()}",
            stale,
        )
    if stale <= expected_lag_days:
        status: Status = "pass"
    elif stale <= fail_after:
        status = "warn"
    else:
        status = "fail"
    return CheckResult(
        name,
        status,
        f"latest date {pd.Timestamp(max_date).date()}, "
        f"{stale} day(s) stale (expected <= {expected_lag_days})",
        stale,
    )


def freshness_from_sql(
    run_sql: RunSql,
    table: str,
    date_column: str,
    as_of: date | str | pd.Timestamp,
    expected_lag_days: int = 1,
    graph: Any | None = None,
) -> CheckResult:
    """Run ``SELECT MAX(date_column)`` through ``run_sql`` and grade it with
    :func:`check_freshness`. ``graph`` defaults to the live knowledge graph."""
    frm, where, prefix = _source(table, graph)
    sql = f"SELECT MAX({prefix}{_ident(date_column)}) AS max_date FROM {frm}{where}"
    out = run_sql(sql)
    value = out.iloc[0, 0] if len(out) else None
    return check_freshness(value, as_of, expected_lag_days, name=f"freshness:{table}")


# ---------------------------------------------------------------------------
# Completeness and uniqueness
# ---------------------------------------------------------------------------


def null_rates(
    df: pd.DataFrame,
    columns: Sequence[str] | None = None,
    max_rate: float = 0.0,
    warn_rate: float | None = None,
) -> list[CheckResult]:
    """Per-column null rate, failing above ``max_rate`` (warning above ``warn_rate``).

    ``warn_rate`` defaults to ``max_rate``, so by default anything above ``max_rate`` fails.
    """
    max_rate = _validate_rate(max_rate, "max_rate")
    warn_at = max_rate if warn_rate is None else _validate_rate(warn_rate, "warn_rate")
    if warn_at > max_rate:
        raise ValueError("warn_rate must be less than or equal to max_rate")
    cols = list(columns) if columns is not None else list(df.columns)
    out = []
    n = len(df)
    for c in cols:
        if c not in df.columns:
            out.append(CheckResult(f"nulls:{c}", "fail", "column missing", None))
            continue
        if n == 0:
            out.append(CheckResult(f"nulls:{c}", "fail", "no rows available to measure null rate"))
            continue
        rate = float(df[c].isna().mean())
        status: Status = "fail" if rate > max_rate else ("warn" if rate > warn_at else "pass")
        out.append(CheckResult(f"nulls:{c}", status, f"{rate:.2%} null ({n} rows)", rate))
    return out


def duplicate_keys(df: pd.DataFrame, keys: Sequence[str], sample: int = 10) -> CheckResult:
    """Fail when the ``keys`` combination is not unique; ``data`` holds sample duplicates."""
    missing = [k for k in keys if k not in df.columns]
    if missing:
        return CheckResult("duplicates", "fail", f"key columns missing: {missing}", None)
    if df.empty:
        return CheckResult(
            f"duplicates:{'+'.join(keys)}", "fail", "no rows available to check key uniqueness"
        )
    dup_mask = df.duplicated(list(keys), keep=False)
    n_dup_rows = int(dup_mask.sum())
    n_extra = int(df.duplicated(list(keys), keep="first").sum())
    if n_extra == 0:
        return CheckResult(f"duplicates:{'+'.join(keys)}", "pass", "keys are unique", 0)
    counts = (
        df[dup_mask]
        .groupby(list(keys), dropna=False)
        .size()
        .rename("rows")
        .sort_values(ascending=False)
        .head(sample)
        .reset_index()
    )
    return CheckResult(
        f"duplicates:{'+'.join(keys)}",
        "fail",
        f"{n_extra} extra row(s) across {n_dup_rows} duplicated rows",
        n_extra,
        counts,
    )


def numeric_profile(
    df: pd.DataFrame,
    column: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    outlier_z: float | None = 6.0,
) -> CheckResult:
    """Check numeric bounds and robust outliers without changing the input.

    Bounds are hard failures. Outliers use the median absolute deviation, with an interquartile
    range fallback when MAD is zero. If both scales are zero for a non-constant column, the
    outlier check warns that it cannot assess the data. Non-numeric, infinite, and missing values
    are reported separately. A constant column has no outliers. Set ``outlier_z=None`` to disable
    the statistical check.
    """
    for value, name in ((minimum, "minimum"), (maximum, "maximum")):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value)
        ):
            raise ValueError(f"{name} must be a finite number or None")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("minimum must be less than or equal to maximum")
    if outlier_z is not None and (
        isinstance(outlier_z, bool)
        or not isinstance(outlier_z, Real)
        or not math.isfinite(outlier_z)
        or outlier_z <= 0
    ):
        raise ValueError("outlier_z must be a finite positive number or None")
    if column not in df.columns:
        return CheckResult(f"numeric:{column}", "fail", "column missing", None)
    converted = pd.to_numeric(df[column], errors="coerce")
    finite = np.isfinite(converted.to_numpy(dtype=float, na_value=np.nan))
    missing_or_invalid = ~finite
    values = converted.to_numpy(dtype=float, na_value=np.nan)[finite]
    if not len(values):
        return CheckResult(f"numeric:{column}", "fail", "no finite numeric values", None)
    invalid_count = int(missing_or_invalid.sum())
    below = int(np.sum(values < minimum)) if minimum is not None else 0
    above = int(np.sum(values > maximum)) if maximum is not None else 0
    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median)))
    q1, q3 = np.quantile(values, [0.25, 0.75])
    iqr = float(q3 - q1)
    outlier_mask = np.zeros(len(values), dtype=bool)
    outlier_method = "disabled" if outlier_z is None else "median_absolute_deviation"
    outlier_evaluable: bool | None = None if outlier_z is None else True
    if outlier_z is not None:
        if mad > 0:
            outlier_mask = np.abs(values - median) / (1.4826 * mad) > outlier_z
        elif np.all(values == median):
            outlier_method = "constant"
        elif iqr > 0:
            outlier_method = "interquartile_range"
            outlier_mask = np.abs(values - median) / (iqr / 1.349) > outlier_z
        else:
            outlier_method = "not_evaluable"
            outlier_evaluable = False
    outliers = values[outlier_mask]
    status: Status = (
        "fail"
        if invalid_count or below or above
        else ("warn" if len(outliers) or outlier_evaluable is False else "pass")
    )
    if outlier_evaluable is None:
        outlier_detail = "outlier check disabled"
    elif outlier_evaluable:
        outlier_detail = f"{len(outliers)} robust outlier(s)"
    else:
        outlier_detail = "outlier check not evaluable because MAD and IQR are zero"
    detail = (
        f"{len(values)} finite value(s); {invalid_count} missing/invalid; "
        f"{below} below minimum; {above} above maximum; {outlier_detail}"
    )
    records = []
    for index, value in zip(df.index[finite], values, strict=True):
        if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
            records.append({"index": index, "value": value, "reason": "outside bounds"})
    records.extend(
        {"index": idx, "value": float(value), "reason": "robust outlier"}
        for idx, value in zip(df.index[finite][outlier_mask], outliers, strict=True)
    )
    return CheckResult(
        f"numeric:{column}",
        status,
        detail,
        {
            "count": len(values),
            "missing_or_invalid": invalid_count,
            "below_minimum": below,
            "above_maximum": above,
            "outliers": len(outliers),
            "median": median,
            "mad": mad,
            "iqr": iqr,
            "outlier_method": outlier_method,
            "outlier_evaluable": outlier_evaluable,
        },
        pd.DataFrame(records) if records else None,
    )


# ---------------------------------------------------------------------------
# Volume anomalies
# ---------------------------------------------------------------------------


def volume_anomalies(
    df: pd.DataFrame,
    date_column: str,
    window: int = 8,
    z_threshold: float = 4.0,
    by_weekday: bool = True,
    start: date | str | None = None,
    end: date | str | None = None,
    min_expected_for_gap: float = 5.0,
) -> CheckResult:
    """Flag days whose row count departs sharply from comparable recent days.

    Daily counts are computed on a complete calendar (days with no rows count as zero, which
    is how ingestion gaps show up). Each day is compared with the previous ``window``
    comparable days -- the same weekday when ``by_weekday`` -- using a robust z-score
    ``(count - median) / scale`` where ``scale`` is the larger of ``1.4826 * MAD`` and the
    Poisson standard deviation ``sqrt(median)`` (small baselines make MAD unstable). Days
    scoring beyond ``z_threshold`` in either direction, and zero-row days where at least
    ``min_expected_for_gap`` rows were expected, are returned in ``data`` with columns
    ``date``, ``count``, ``expected``, ``z``, ``kind`` (``spike``, ``drop`` or ``gap``).
    """
    if date_column not in df.columns:
        raise ValueError(f"date_column {date_column!r} is missing from the data")
    if isinstance(window, bool) or not isinstance(window, Integral) or window < 3:
        raise ValueError("window must be an integer of at least 3 comparable days")
    if (
        isinstance(z_threshold, bool)
        or not isinstance(z_threshold, Real)
        or not math.isfinite(z_threshold)
        or z_threshold <= 0
    ):
        raise ValueError("z_threshold must be a finite positive number")
    if (
        isinstance(min_expected_for_gap, bool)
        or not isinstance(min_expected_for_gap, Real)
        or not math.isfinite(min_expected_for_gap)
        or min_expected_for_gap < 0
    ):
        raise ValueError("min_expected_for_gap must be a finite non-negative number")

    dates = pd.to_datetime(df[date_column]).dt.normalize()
    if dates.empty and (start is None or end is None):
        return CheckResult(f"volume:{date_column}", "warn", "no rows or date range available", 0)
    try:
        lo = pd.Timestamp(start).normalize() if start is not None else dates.min()
        hi = pd.Timestamp(end).normalize() if end is not None else dates.max()
    except (TypeError, ValueError) as exc:
        raise ValueError("start and end must be valid calendar dates") from exc
    if pd.isna(lo) or pd.isna(hi):
        raise ValueError("start and end must be valid calendar dates")
    if lo > hi:
        raise ValueError("start must be on or before end")
    idx = pd.date_range(lo, hi, freq="D")
    counts = dates.value_counts().reindex(idx, fill_value=0).astype(float)

    frame = pd.DataFrame({"date": idx, "count": counts.to_numpy()})
    frame["key"] = frame["date"].dt.day_of_week if by_weekday else 0
    med, mad = [], []
    for _, grp in frame.groupby("key", sort=False):
        c = grp["count"]
        roll = c.shift(1).rolling(window, min_periods=max(3, window // 2))
        m = roll.median()
        a = roll.apply(lambda v: np.median(np.abs(v - np.median(v))), raw=True)
        med.append(m)
        mad.append(a)
    frame["expected"] = pd.concat(med).sort_index()
    scale = pd.concat(mad).sort_index() * 1.4826
    scale = np.maximum(scale, np.sqrt(frame["expected"].clip(lower=1)))
    frame["z"] = (frame["count"] - frame["expected"]) / scale
    gap = (frame["count"] == 0) & (frame["expected"] >= min_expected_for_gap)
    flagged = frame[(frame["z"].abs() >= z_threshold) | gap].copy()
    flagged["kind"] = np.where(
        flagged["count"] == 0, "gap", np.where(flagged["z"] > 0, "spike", "drop")
    )
    flagged = flagged[["date", "count", "expected", "z", "kind"]].reset_index(drop=True)
    n = len(flagged)
    status: Status = "pass" if n == 0 else ("fail" if (flagged["kind"] == "gap").any() else "warn")
    detail = (
        "no anomalous days"
        if n == 0
        else (
            f"{n} anomalous day(s): "
            + ", ".join(f"{r.date.date()} {r.kind}" for r in flagged.head(5).itertuples())
        )
    )
    return CheckResult(f"volume:{date_column}", status, detail, n, flagged)


# ---------------------------------------------------------------------------
# Test-record leakage
# ---------------------------------------------------------------------------


def _parse_test_flag(value: Any) -> bool:
    """Interpret common warehouse boolean encodings without Python truthiness."""
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        missing = False
    if isinstance(missing, (bool, np.bool_)) and missing:
        return False
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, Real):
        if math.isfinite(value) and value in (0, 1):
            return bool(value)
        raise ValueError("test flag values must use boolean, 0/1, or true/false encodings")
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off", ""}:
            return False
    raise ValueError("test flag values must use boolean, 0/1, or true/false encodings")


def test_record_leakage(
    df: pd.DataFrame,
    flag_column: str | None = "is_test",
    text_columns: Iterable[str] | None = None,
    patterns: Sequence[str] = DEFAULT_TEST_PATTERNS,
    max_rate: float = 0.0,
) -> CheckResult:
    """Detect test or synthetic-QA records that should have been filtered out.

    Counts rows where ``flag_column`` is true (accepting booleans, 0/1, and common textual
    boolean encodings), plus rows where any of ``text_columns`` (default: every string column)
    matches one of ``patterns`` (case-insensitive). An empty ``patterns`` sequence disables
    text matching. Missing flag values count as false; invalid non-missing flag values raise
    ``ValueError``. Fails when the leaked share exceeds ``max_rate``.
    """
    max_rate = _validate_rate(max_rate, "max_rate")
    n = len(df)
    if n == 0:
        return CheckResult("test_records", "fail", "no rows available to check test-record leakage")
    mask = pd.Series(False, index=df.index)
    reasons = []
    if flag_column and flag_column in df.columns:
        flagged = df[flag_column].map(_parse_test_flag).astype(bool)
        if flagged.any():
            reasons.append(f"{int(flagged.sum())} flagged by {flag_column}")
        mask |= flagged
    cols = (
        list(text_columns)
        if text_columns is not None
        else [c for c in df.columns if df[c].dtype == object or pd.api.types.is_string_dtype(df[c])]
    )
    if patterns:
        rx = re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)
        for c in cols:
            if c not in df.columns:
                continue
            hit = df[c].astype("string").str.contains(rx, na=False)
            if hit.any():
                reasons.append(f"{int(hit.sum())} matching patterns in {c}")
            mask |= hit
    leaked = int(mask.sum())
    rate = leaked / n if n else 0.0
    status: Status = "fail" if rate > max_rate else "pass"
    detail = (
        "no test records found"
        if leaked == 0
        else (f"{leaked} test-like row(s) ({rate:.2%}): " + "; ".join(reasons))
    )
    return CheckResult(
        "test_records", status, detail, leaked, df[mask].head(20) if leaked else None
    )


test_record_leakage.__test__ = False  # type: ignore[attr-defined]  # not a pytest test


# ---------------------------------------------------------------------------
# Composite
# ---------------------------------------------------------------------------


def run_checks(
    df: pd.DataFrame,
    *,
    date_column: str | None = None,
    as_of: date | str | None = None,
    expected_lag_days: int = 1,
    keys: Sequence[str] | None = None,
    required_columns: Sequence[str] | None = None,
    flag_column: str | None = "is_test",
    volume: bool = True,
    numeric_bounds: Mapping[str, tuple[float | None, float | None]] | None = None,
) -> DataQualityReport:
    """Run the standard battery on one frame and return a :class:`DataQualityReport`.

    ``numeric_bounds`` maps column names to inclusive ``(minimum, maximum)`` bounds. Either
    bound can be ``None``. Numeric checks report robust outliers as warnings.
    """
    if df.empty:
        return DataQualityReport(
            [CheckResult("row_count", "fail", "no rows available for data-quality checks", 0)]
        )
    results: list[CheckResult] = []
    if date_column and as_of is not None:
        mx = pd.to_datetime(df[date_column]).max() if len(df) else None
        results.append(check_freshness(mx, as_of, expected_lag_days))
    if required_columns:
        results.extend(null_rates(df, required_columns))
    if keys:
        results.append(duplicate_keys(df, keys))
    if flag_column is not None:
        results.append(test_record_leakage(df, flag_column, text_columns=[]))
    for column, bounds in (numeric_bounds or {}).items():
        if len(bounds) != 2:
            raise ValueError(f"numeric bounds for {column!r} must contain minimum and maximum")
        results.append(numeric_profile(df, column, minimum=bounds[0], maximum=bounds[1]))
    if volume and date_column and len(df):
        results.append(volume_anomalies(df, date_column))
    return DataQualityReport(results)


def run_table_checks(
    run_sql: RunSql,
    table: str,
    *,
    date_column: str | None = None,
    as_of: date | str | None = None,
    keys: Sequence[str] | None = None,
    required_columns: Sequence[str] | None = None,
    flag_column: str | None = None,
    numeric_bounds: Mapping[str, tuple[float | None, float | None]] | None = None,
    limit: int | None = None,
    graph: Any | None = None,
) -> DataQualityReport:
    """Pull ``table`` through ``run_sql`` (optionally limited) and run :func:`run_checks`.
    ``limit=None`` reads all rows; a positive integer bounds the rows read. A zero-row
    result cannot support meaningful data-quality checks, so a zero limit is rejected. Numeric
    bounds use the same inclusive rules as :func:`run_checks`. ``graph`` defaults to the live
    knowledge graph."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, Integral) or limit <= 0
    ):
        raise ValueError("limit must be a positive integer or None")
    frm, where, _ = _source(table, graph)
    limit_clause = f" LIMIT {int(limit)}" if limit is not None else ""
    sql = f"SELECT * FROM {frm}{where}{limit_clause}"
    df = run_sql(sql)
    return run_checks(
        df,
        date_column=date_column,
        as_of=as_of,
        keys=keys,
        required_columns=required_columns,
        flag_column=flag_column,
        numeric_bounds=numeric_bounds,
    )


__all__ = [
    "CheckResult",
    "DataQualityReport",
    "check_freshness",
    "duplicate_keys",
    "freshness_from_sql",
    "null_rates",
    "numeric_profile",
    "run_checks",
    "run_table_checks",
    "test_record_leakage",
    "volume_anomalies",
]
