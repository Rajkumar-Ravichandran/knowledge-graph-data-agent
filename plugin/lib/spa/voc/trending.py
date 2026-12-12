"""Topic volume over time and detection of topics trending above their baseline."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
import pandas as pd

from spa import periods

Grain = Literal["D", "W", "M"]


def _period(df: pd.DataFrame, date_column: str, grain: Grain) -> pd.Series:
    d = pd.to_datetime(df[date_column]).dt.normalize()
    if grain == "D":
        return d
    if grain == "W":
        return periods.week_start_series(d)
    if grain == "M":
        return d.dt.to_period("M").dt.to_timestamp()
    raise ValueError(f"grain must be 'D', 'W' ({periods.WEEK_START_NAME}-start weeks) or 'M'")


def _last_complete_period(df: pd.DataFrame, date_column: str, grain: Grain) -> pd.Timestamp:
    """Latest period whose last day is covered by the data (the newest period is usually still
    filling up, and a partial period always looks like a drop)."""
    last_day = pd.to_datetime(df[date_column]).max().normalize()
    name = {"D": "day", "W": "week", "M": "month"}[grain]
    start = periods.period_start(last_day, name)
    if periods.period_end(last_day, name) > last_day.date():
        start = periods.period_start(start - pd.Timedelta(days=1).to_pytimedelta(), name)
    return pd.Timestamp(start)


def topic_counts(
    df: pd.DataFrame,
    by: str = "topic",
    grain: Grain = "W",
    date_column: str = "contact_date",
    share: bool = False,
) -> pd.DataFrame:
    """Counts per period (rows) and ``by`` value (columns), zero-filled on a full calendar.

    With ``share=True`` each row is divided by its total, giving the topic mix per period.
    """
    if df.empty:
        return pd.DataFrame()
    period = _period(df, date_column, grain)
    table = pd.crosstab(period, df[by]).sort_index()
    freq = {"D": "D", "W": periods.PANDAS_WEEK_START_FREQ, "M": "MS"}[grain]
    full = pd.date_range(table.index.min(), table.index.max(), freq=freq)
    table = table.reindex(full, fill_value=0)
    table.index.name = "period"
    table.columns.name = by
    if share:
        totals = table.sum(axis=1).replace(0, np.nan)
        table = table.div(totals, axis=0).fillna(0.0)
    return table


def detect_trending(
    df: pd.DataFrame,
    by: str = "topic",
    grain: Grain = "W",
    date_column: str = "contact_date",
    baseline_periods: int = 8,
    z_threshold: float = 3.0,
    min_count: int = 10,
    current_period: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    """Compare the current period's count per ``by`` value with its recent baseline.

    The z-score uses the larger of the baseline's sample standard deviation and the Poisson
    standard deviation ``sqrt(mean)`` so that quiet, stable topics do not trend on noise.

    Args:
        df: Transcripts (one row per contact).
        by: Column to trend (``topic`` or ``friction_point``).
        grain: Period grain.
        date_column: Date column.
        baseline_periods: Prior periods forming the baseline.
        z_threshold: z at or above which a value is marked trending.
        min_count: Minimum current count to be marked trending.
        current_period: Date within the period to evaluate (default: the latest *complete*
            period in the data; a period is complete when the data reach its last day). For
            timezone-aware date columns, aware values are converted to that timezone and naive
            values are interpreted in it. For naive date columns, an aware value's local date
            is used.

    Returns:
        Frame with ``value``, ``current``, ``baseline_mean``, ``lift`` (current / baseline),
        ``z`` and ``trending``, sorted by ``z`` descending.
    """
    table = topic_counts(df, by, grain, date_column)
    if table.empty:
        return pd.DataFrame(columns=["value", "current", "baseline_mean", "lift", "z", "trending"])
    if current_period is None:
        cur = _last_complete_period(df, date_column, grain)
    else:
        current_timestamp = pd.Timestamp(current_period)
        date_timezone = pd.to_datetime(df[date_column]).dt.tz
        if date_timezone is None:
            if current_timestamp.tzinfo is not None:
                current_timestamp = current_timestamp.tz_localize(None)
        elif current_timestamp.tzinfo is None:
            current_timestamp = current_timestamp.tz_localize(
                date_timezone, ambiguous=True, nonexistent="shift_forward"
            )
        else:
            current_timestamp = current_timestamp.tz_convert(date_timezone)
        cur = _period(pd.DataFrame({date_column: [current_timestamp]}), date_column, grain).iloc[0]
    if cur not in table.index:
        raise ValueError(f"period {cur.date()} not in data")
    pos = table.index.get_loc(cur)
    base = table.iloc[max(0, pos - baseline_periods) : pos]
    rows = []
    for value in table.columns:
        c = float(table.loc[cur, value])
        b = base[value].astype(float)
        mean = float(b.mean()) if len(b) else float("nan")
        sd = float(b.std(ddof=1)) if len(b) > 1 else 0.0
        scale = max(sd, math.sqrt(mean) if mean > 0 else 1.0)
        z = (c - mean) / scale if len(b) else float("nan")
        lift = c / mean if mean else float("inf") if c else float("nan")
        rows.append(
            {
                "value": value,
                "current": int(c),
                "baseline_mean": mean,
                "lift": lift,
                "z": z,
                "trending": bool(len(b) and z >= z_threshold and c >= min_count),
            }
        )
    return pd.DataFrame(rows).sort_values("z", ascending=False).reset_index(drop=True)


__all__ = ["detect_trending", "topic_counts"]
