from datetime import date

import pytest

from spa.periods import complete_period_window, period_end, period_start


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
