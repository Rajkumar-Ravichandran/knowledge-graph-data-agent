"""Date-window helpers that keep weekly reporting and forward-looking metrics honest.

Weeks follow `spa.periods` (the KG's `operating-calendar`: Sunday to Saturday). A week is
*complete* only once its last day is strictly before the reference date, so a report run on a
Friday never shows a partial week.

Forward-looking outcomes (for example "did the customer contact us again within 7 days?")
are only defined for events whose whole follow-up window has been observed. The guards here
drop or flag events too recent to judge, which otherwise bias repeat rates downward.
"""

from __future__ import annotations

import warnings
from datetime import date, timedelta

import numpy as np
import pandas as pd

from spa import periods

DateLike = date | str | pd.Timestamp


def _timestamp(value: DateLike, field: str) -> pd.Timestamp:
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{field} must be a valid date") from error
    if pd.isna(timestamp):
        raise ValueError(f"{field} must be a valid date")
    return timestamp


def _d(value: DateLike) -> date:
    return _timestamp(value, "date").date()


def week_start(day: DateLike) -> date:
    """The first day of the week containing ``day`` (see :mod:`spa.periods`)."""
    return periods.week_start(day)


def week_end(day: DateLike) -> date:
    """The last day of the week containing ``day``."""
    return week_start(day) + timedelta(days=6)


def is_complete_week(start: DateLike, as_of: DateLike) -> bool:
    """True when the week starting at ``start`` ended before ``as_of``."""
    s = _d(start)
    if s != week_start(s):
        raise ValueError(f"{s} is not a {periods.WEEK_START_NAME} (the first day of a week)")
    return s + timedelta(days=6) < _d(as_of)


def last_completed_week(as_of: DateLike) -> tuple[date, date]:
    """The most recent complete week that ended strictly before ``as_of``."""
    d = _d(as_of)
    start = week_start(d)
    end = start + timedelta(days=6)
    if end < d:
        return start, end
    start -= timedelta(days=7)
    return start, start + timedelta(days=6)


def complete_weeks(as_of: DateLike, n_weeks: int) -> list[tuple[date, date]]:
    """The last ``n_weeks`` complete weeks as ``(first day, last day)`` pairs, oldest first."""
    if n_weeks < 1:
        raise ValueError("n_weeks must be at least 1")
    start, _ = last_completed_week(as_of)
    weeks = [
        (start - timedelta(days=7 * i), start - timedelta(days=7 * i) + timedelta(days=6))
        for i in range(n_weeks)
    ]
    return weeks[::-1]


def complete_weeks_between(start: DateLike, end: DateLike) -> list[tuple[date, date]]:
    """Every complete week lying entirely within ``[start, end]``."""
    s, e = _d(start), _d(end)
    first = week_start(s)
    if first < s:
        first += timedelta(days=7)
    out = []
    while first + timedelta(days=6) <= e:
        out.append((first, first + timedelta(days=6)))
        first += timedelta(days=7)
    return out


def add_week_column(df: pd.DataFrame, date_column: str, name: str = "week_start") -> pd.DataFrame:
    """Return a copy of ``df`` with the week start of each row's date."""
    out = df.copy()
    out[name] = periods.week_start_series(out[date_column])
    return out


def clip_to_complete_weeks(df: pd.DataFrame, date_column: str, as_of: DateLike) -> pd.DataFrame:
    """Drop rows that fall in the in-progress week (or later) relative to ``as_of``,
    and rows before the first complete week present in the data. For timezone-aware date
    columns, an aware ``as_of`` instant is converted to the column's timezone before its date
    determines the reporting week; a naive ``as_of`` is interpreted as a local calendar date."""
    d = pd.to_datetime(df[date_column]).dt.normalize()
    if d.empty:
        return df.copy()
    reference = _timestamp(as_of, "as_of")
    if d.dt.tz is not None and reference.tzinfo is not None:
        reference = reference.tz_convert(d.dt.tz)
    _, last_end = last_completed_week(reference.date())
    first = week_start(d.min())
    if first < d.min().date():
        first += timedelta(days=7)
    # Compare calendar dates so timezone-aware input can use the same
    # date-based complete-week boundaries without mixing aware and naive values.
    calendar_days = d.dt.date
    mask = (calendar_days >= first) & (calendar_days <= last_end)
    return df[mask].copy()


# ---------------------------------------------------------------------------
# Forward-looking window guards
# ---------------------------------------------------------------------------


def observable_mask(
    event_dates: pd.Series,
    window_days: int,
    data_max_date: DateLike,
) -> pd.Series:
    """True where an event's follow-up window ``(event, event + window_days]`` is fully
    covered by data loaded through ``data_max_date``. The comparison uses calendar dates;
    an aware cutoff contributes the date in its own timezone."""
    if window_days <= 0:
        raise ValueError("window_days must be positive")
    d = pd.to_datetime(event_dates)
    data_max = _timestamp(data_max_date, "data_max_date")
    # This is a calendar-day window, so compare dates rather than elapsed 24-hour
    # durations. Keep each value's own date: aware cutoffs follow the same
    # calendar-date semantics as last_observable_event_date. Extracting dates
    # directly also avoids ambiguous or nonexistent local-midnight localization.
    event_days = d.dt.date
    cutoff_day = data_max.date()
    return event_days + timedelta(days=window_days) <= cutoff_day


def last_observable_event_date(window_days: int, data_max_date: DateLike) -> date:
    """Latest event date whose ``window_days`` follow-up has been fully observed."""
    if window_days <= 0:
        raise ValueError("window_days must be positive")
    return _timestamp(data_max_date, "data_max_date").date() - timedelta(days=window_days)


def assert_window_observed(
    period_end: DateLike,
    window_days: int,
    data_max_date: DateLike,
) -> None:
    """Raise when a forward-looking metric for events up to ``period_end`` cannot be computed
    yet because the follow-up window extends past the loaded data."""
    limit = last_observable_event_date(window_days, data_max_date)
    if _d(period_end) > limit:
        raise ValueError(
            f"a {window_days}-day forward-looking metric for events through {_d(period_end)} "
            f"needs data through {_d(period_end) + timedelta(days=window_days)}, but data end "
            f"at {_d(data_max_date)}; the latest complete event date is {limit}"
        )


def forward_looking_outcome(
    events: pd.DataFrame,
    entity_column: str,
    time_column: str,
    window: pd.Timedelta | str = "7D",
    min_gap: pd.Timedelta | str = "0s",
    data_max_time: DateLike | None = None,
) -> pd.Series:
    """For each event, whether the same entity has another event within ``window`` after it.

    Args:
        events: One row per event.
        entity_column: Entity identifier (for example customer id).
        time_column: Event timestamp or date.
        window: Follow-up window length.
        min_gap: Follow-ups closer than this are treated as the same event (duplicate rows).
            A follow-up must be strictly later than the event even when ``min_gap`` is zero.
        data_max_time: When given, events whose window is not fully observed get ``NA``
            instead of a misleading ``0``. If only one timestamp is timezone-aware, naive
            timestamps are interpreted in that timestamp's timezone. Event values with mixed
            UTC offsets (for example across a daylight-saving transition) are normalised to UTC;
            mixing aware and naive event values is rejected.

    Returns:
        A nullable ``Int8`` Series aligned to ``events.index`` with 1, 0 or ``<NA>``.
    """
    win = pd.Timedelta(window)
    gap = pd.Timedelta(min_gap)
    if win <= pd.Timedelta(0):
        raise ValueError("window must be positive")
    if gap < pd.Timedelta(0) or gap >= win:
        raise ValueError("min_gap must be non-negative and shorter than window")

    timestamps = events[time_column]
    # Pandas represents mixed UTC offsets (common across DST boundaries) as object dtype in
    # older releases and rejects them by default in newer ones. Preserve the actual instants by
    # normalising that case to UTC; keep uniform-zone and naive inputs on their existing path.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            t = pd.to_datetime(timestamps)
    except (TypeError, ValueError):
        t = None
    if t is None or not pd.api.types.is_datetime64_any_dtype(t.dtype):
        non_missing = timestamps.dropna()
        aware = non_missing.map(lambda value: pd.Timestamp(value).tzinfo is not None)
        if aware.any() and not aware.all():
            raise ValueError("event timestamps cannot mix timezone-aware and naive values")
        if aware.any():
            t = pd.to_datetime(timestamps, utc=True)
        else:
            t = pd.to_datetime(timestamps)
    data_max = _timestamp(data_max_time, "data_max_time") if data_max_time is not None else None
    event_tz = t.dt.tz
    if data_max is not None:
        if event_tz is not None and data_max.tzinfo is None:
            # A naive cutoff accompanying zoned event data is in that data's local timezone.
            data_max = data_max.tz_localize(event_tz)
        elif event_tz is None and data_max.tzinfo is not None:
            # Likewise, interpret naive event timestamps in the cutoff's timezone.
            t = t.dt.tz_localize(data_max.tzinfo)
    valid = events[entity_column].notna().to_numpy() & t.notna().to_numpy()
    work = pd.DataFrame(
        {
            "entity": events[entity_column].to_numpy()[valid],
            "t": t.to_numpy()[valid],
            "pos": np.flatnonzero(valid),
        }
    )
    work = work.sort_values(["entity", "t"], kind="stable")
    result = np.zeros(len(events), dtype="int8")
    for _, grp in work.groupby("entity", sort=False):
        times = grp["t"].to_numpy()
        lo = times + max(gap, pd.Timedelta(1, "ns"))
        hi = times + win
        left = np.searchsorted(times, lo, side="left")
        right = np.searchsorted(times, hi, side="right")
        result[grp["pos"].to_numpy()] = (right > left).astype("int8")
    out = pd.Series(result, index=events.index).astype("Int8")
    out[~valid] = pd.NA
    if data_max is not None:
        unobserved = (t + win) > data_max
        out[unobserved.to_numpy()] = pd.NA
    return out


def repeat_rate(
    events: pd.DataFrame,
    entity_column: str,
    time_column: str,
    window_days: int = 7,
    data_max_time: DateLike | None = None,
) -> float:
    """Share of events followed by another event from the same entity within ``window_days``,
    computed only over events whose window is fully observed."""
    flags = forward_looking_outcome(
        events, entity_column, time_column, f"{window_days}D", data_max_time=data_max_time
    )
    valid = flags.dropna()
    return float(valid.mean()) if len(valid) else float("nan")


__all__ = [
    "add_week_column",
    "assert_window_observed",
    "clip_to_complete_weeks",
    "complete_weeks",
    "complete_weeks_between",
    "forward_looking_outcome",
    "is_complete_week",
    "last_completed_week",
    "last_observable_event_date",
    "observable_mask",
    "repeat_rate",
    "week_end",
    "week_start",
]
