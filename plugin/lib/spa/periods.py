"""The reporting calendar: one definition of a week (and of period bounds) for all code.

The KG node `operating-calendar` is the source: weeks start on Sunday and run to Saturday.
Python helpers (`spa.analytics.data_utils`, `spa.voc.trending`) and generated SQL
(`spa.sql.builder`) all read the constants here, so a week is never Monday–Sunday in one
module and Sunday–Saturday in another. DuckDB's bare `DATE_TRUNC('week', ...)` is ISO
(Monday); :func:`period_trunc_sql` shifts it to match Sunday starts.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

WEEK_START = 6  # date.weekday() of the first day of a week: 6 = Sunday (operating-calendar)
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
WEEK_START_NAME = _DAYS[WEEK_START]
WEEK_END_NAME = _DAYS[(WEEK_START + 6) % 7]
PANDAS_WEEK_START_FREQ = "W-" + WEEK_START_NAME[:3].upper()  # date_range of week starts

GRAINS = ("day", "week", "month", "quarter", "year")


def _d(value: date | str | pd.Timestamp | None) -> date:
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        raise ValueError("date value must not be missing")
    return timestamp.date()


def week_start(day: date | str | pd.Timestamp) -> date:
    """The first day of the week containing ``day``."""
    d = _d(day)
    return d - timedelta(days=(d.weekday() - WEEK_START) % 7)


def week_start_series(dates: pd.Series) -> pd.Series:
    """Vectorised :func:`week_start` for a datetime-like Series (normalised timestamps)."""
    d = pd.to_datetime(dates).dt.normalize()
    if d.dt.tz is not None:
        # Subtracting Timedelta(days=...) means elapsed 24-hour periods, which
        # can land at 23:00 or 01:00 across DST. Compute calendar dates first,
        # then restore local midnight in the input timezone. When midnight is
        # ambiguous, choose its DST occurrence; when it does not exist, use the
        # first representable local instant on that date.
        starts = d.dt.date.map(lambda day: week_start(day) if not pd.isna(day) else pd.NaT)
        return (
            pd.to_datetime(starts)
            .dt.tz_localize(d.dt.tz, ambiguous=True, nonexistent="shift_forward")
            .rename(dates.name)
        )
    return d - pd.to_timedelta((d.dt.day_of_week - WEEK_START) % 7, unit="D")


def period_start(day: date | str | pd.Timestamp, grain: str) -> date:
    """First day of the ``grain`` period containing ``day``."""
    d = _d(day)
    if grain == "day":
        return d
    if grain == "week":
        return week_start(d)
    if grain == "month":
        return d.replace(day=1)
    if grain == "quarter":
        return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)
    if grain == "year":
        return date(d.year, 1, 1)
    raise ValueError(f"unknown grain {grain!r}; use one of {GRAINS}")


def next_period_start(day: date | str | pd.Timestamp, grain: str) -> date:
    """First day of the period after the one containing ``day``."""
    s = period_start(day, grain)
    if grain == "day":
        return s + timedelta(days=1)
    if grain == "week":
        return s + timedelta(days=7)
    months = {"month": 1, "quarter": 3, "year": 12}[grain]
    m = s.month - 1 + months
    return date(s.year + m // 12, m % 12 + 1, 1)


def period_end(day: date | str | pd.Timestamp, grain: str) -> date:
    """Last day of the ``grain`` period containing ``day``."""
    return next_period_start(day, grain) - timedelta(days=1)


def complete_period_window(
    start: date | str | pd.Timestamp, end: date | str | pd.Timestamp, grain: str
) -> tuple[date, date] | None:
    """``[start, end]`` shrunk to whole ``grain`` periods; ``None`` when none fits."""
    s, e = _d(start), _d(end)
    first = period_start(s, grain)
    if first < s:
        first = next_period_start(s, grain)
    last = period_end(e, grain)
    if last > e:
        last = period_start(e, grain) - timedelta(days=1)
    return (first, last) if first <= last else None


def period_trunc_sql(grain: str, column: str) -> str:
    """SQL expression for the start of ``column``'s period, consistent with :func:`week_start`."""
    if grain not in GRAINS:
        raise ValueError(f"unknown grain {grain!r}; use one of {GRAINS}")
    if grain == "week" and WEEK_START != 0:  # DATE_TRUNC('week') is ISO (Monday) everywhere
        shift = (7 - WEEK_START) % 7
        return (
            f"CAST(DATE_TRUNC('week', {column} + INTERVAL '{shift}' DAY) "
            f"- INTERVAL '{shift}' DAY AS DATE)"
        )
    return f"DATE_TRUNC('{grain}', {column})"


__all__ = [
    "GRAINS",
    "PANDAS_WEEK_START_FREQ",
    "WEEK_END_NAME",
    "WEEK_START",
    "WEEK_START_NAME",
    "complete_period_window",
    "next_period_start",
    "period_end",
    "period_start",
    "period_trunc_sql",
    "week_start",
    "week_start_series",
]
