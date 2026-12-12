from datetime import date

import pandas as pd
import pytest

from spa.periods import (
    complete_period_window,
    period_end,
    period_start,
    week_start,
    week_start_series,
)


@pytest.mark.parametrize("missing", [pd.NaT, None, pd.NA, float("nan"), "NaT"])
@pytest.mark.parametrize(
    "period_function",
    [lambda value: period_start(value, "month"), week_start],
    ids=["period_start", "week_start"],
)
def test_period_functions_reject_missing_dates(missing, period_function) -> None:
    with pytest.raises(ValueError, match="date value must not be missing"):
        period_function(missing)


def test_complete_week_window_uses_sunday_through_saturday() -> None:
    assert complete_period_window("2025-06-08", "2025-06-14", "week") == (
        date(2025, 6, 8),
        date(2025, 6, 14),
    )


def test_partial_period_returns_none() -> None:
    assert complete_period_window("2025-06-09", "2025-06-13", "week") is None


@pytest.mark.parametrize(
    ("day", "grain", "expected"),
    [
        ("2025-12-31", "year", date(2025, 12, 31)),
        ("2025-12-31", "quarter", date(2025, 12, 31)),
    ],
)
def test_period_end_handles_year_boundary(day: str, grain: str, expected: date) -> None:
    assert period_end(day, grain) == expected
    assert period_start(day, grain) <= expected


@pytest.mark.parametrize(
    ("dates", "expected"),
    [
        (["2026-03-09T12:00:00-07:00"], "2026-03-08T00:00:00-08:00"),
        (["2026-11-02T12:00:00-08:00"], "2026-11-01T00:00:00-07:00"),
    ],
)
def test_week_start_series_preserves_local_midnight_across_dst(dates, expected) -> None:
    series = pd.Series(pd.to_datetime(dates, utc=True).tz_convert("America/Los_Angeles"))

    actual = week_start_series(series)

    assert actual.iloc[0] == pd.Timestamp(expected)
    assert actual.dt.tz == series.dt.tz


def test_week_start_series_shifts_nonexistent_midnight_to_first_valid_time() -> None:
    series = pd.Series(pd.date_range("2018-11-05 12:00", periods=1, tz="America/Sao_Paulo"))

    actual = week_start_series(series).iloc[0]

    assert actual == pd.Timestamp("2018-11-04 01:00", tz="America/Sao_Paulo")
