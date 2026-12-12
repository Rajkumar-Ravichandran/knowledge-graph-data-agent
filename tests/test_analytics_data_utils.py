"""Complete Sunday–Saturday weeks (KG `operating-calendar`) and forward-looking window guards."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from spa.analytics import data_utils as du


@pytest.mark.parametrize(
    ("today", "expected_start", "expected_end"),
    [
        (date(2025, 6, 13), date(2025, 6, 1), date(2025, 6, 7)),  # Friday: current week open
        (date(2025, 6, 14), date(2025, 6, 1), date(2025, 6, 7)),  # Saturday
        (date(2025, 6, 15), date(2025, 6, 8), date(2025, 6, 14)),  # Sunday: prior week closed Sat
        (date(2025, 6, 16), date(2025, 6, 8), date(2025, 6, 14)),  # Monday: prior week closed Sat
    ],
)
def test_last_completed_week(today, expected_start, expected_end):
    start, end = du.last_completed_week(today)
    assert start == expected_start and end == expected_end
    assert start.weekday() == 6 and end.weekday() == 5
    assert end < today


def test_week_helpers():
    assert du.week_start("2025-06-11") == date(2025, 6, 8)
    assert du.week_end("2025-06-11") == date(2025, 6, 14)
    assert du.week_start("2025-06-09") == date(2025, 6, 8)
    assert du.week_start("2025-06-15") == date(2025, 6, 15)
    assert du.is_complete_week("2025-06-08", "2025-06-16")
    assert du.is_complete_week("2025-06-08", "2025-06-15")
    assert not du.is_complete_week("2025-06-08", "2025-06-14")
    with pytest.raises(ValueError, match="Sunday"):
        du.is_complete_week("2025-06-09", "2025-07-01")
    weeks = du.complete_weeks("2025-06-13", 3)
    assert [w[0] for w in weeks] == [date(2025, 5, 18), date(2025, 5, 25), date(2025, 6, 1)]
    between = du.complete_weeks_between("2025-06-02", "2025-06-28")
    assert between == [
        (date(2025, 6, 8), date(2025, 6, 14)),
        (date(2025, 6, 15), date(2025, 6, 21)),
        (date(2025, 6, 22), date(2025, 6, 28)),
    ]


def test_clip_and_week_column():
    df = pd.DataFrame({"d": pd.date_range("2025-06-04", "2025-06-20", freq="D")})
    clipped = du.clip_to_complete_weeks(df, "d", "2025-06-20")
    assert clipped["d"].min() == pd.Timestamp("2025-06-08")
    assert clipped["d"].max() == pd.Timestamp("2025-06-14")
    wk = du.add_week_column(df, "d")
    assert (wk["week_start"].dt.day_of_week == 6).all()


def test_clip_to_complete_weeks_accepts_timezone_aware_dates_across_dst():
    df = pd.DataFrame(
        {"d": pd.date_range("2026-03-01", "2026-03-20", freq="D", tz="America/Los_Angeles")}
    )

    clipped = du.clip_to_complete_weeks(df, "d", "2026-03-20")

    assert clipped["d"].min() == pd.Timestamp("2026-03-01T00:00:00-08:00")
    assert clipped["d"].max() == pd.Timestamp("2026-03-14T00:00:00-07:00")


def test_clip_to_complete_weeks_interprets_aware_as_of_in_column_timezone():
    df = pd.DataFrame(
        {"d": pd.date_range("2026-03-01", "2026-03-15", freq="D", tz="America/Los_Angeles")}
    )

    clipped = du.clip_to_complete_weeks(df, "d", "2026-03-15T00:30:00+00:00")

    assert clipped["d"].min() == pd.Timestamp("2026-03-01T00:00:00-08:00")
    assert clipped["d"].max() == pd.Timestamp("2026-03-07T00:00:00-08:00")


def test_python_weeks_match_sql_date_trunc_week():
    """data_utils, voc.trending and the SQL builder share one week definition."""
    import duckdb

    from spa import periods
    from spa.voc.trending import topic_counts

    days = pd.date_range("2025-01-01", "2025-12-31", freq="D")
    sql = periods.period_trunc_sql("week", "d")
    con = duckdb.connect()
    con.register("t", pd.DataFrame({"d": days.date}))
    trunc = con.execute(f"SELECT d, {sql} AS w FROM t ORDER BY d").fetchdf()
    py = [du.week_start(d) for d in days]
    assert [pd.Timestamp(w).date() for w in trunc["w"]] == py
    counts = topic_counts(pd.DataFrame({"contact_date": days, "topic": "x"}), grain="W")
    assert set(counts.index.date) <= set(py)


def test_window_guards():
    s = pd.Series(pd.to_datetime(["2025-06-01", "2025-06-20", "2025-06-24"]))
    assert du.observable_mask(s, 7, "2025-06-27").tolist() == [True, True, False]
    assert du.last_observable_event_date(7, "2025-06-27") == date(2025, 6, 20)
    du.assert_window_observed("2025-06-20", 7, "2025-06-27")
    with pytest.raises(ValueError, match="needs data through"):
        du.assert_window_observed("2025-06-21", 7, "2025-06-27")
    with pytest.raises(ValueError):
        du.observable_mask(s, 0, "2025-06-27")


def test_observable_mask_aligns_naive_cutoff_to_event_timezone():
    event_dates = pd.Series(
        pd.date_range("2025-06-01", periods=2, freq="D", tz="America/Los_Angeles")
    )

    mask = du.observable_mask(event_dates, 1, "2025-06-02 12:00:00")

    assert mask.tolist() == [True, False]


def test_observable_mask_aligns_naive_event_dates_to_cutoff_timezone():
    event_dates = pd.Series(pd.to_datetime(["2025-06-01", "2025-06-02"]))

    mask = du.observable_mask(event_dates, 1, "2025-06-02 12:00:00-07:00")

    assert mask.tolist() == [True, False]


def test_observable_mask_uses_calendar_days_across_spring_forward():
    event_dates = pd.Series(
        pd.date_range("2026-03-08", periods=2, freq="D", tz="America/Los_Angeles")
    )

    mask = du.observable_mask(event_dates, 1, "2026-03-09")

    assert mask.tolist() == [True, False]


def test_observable_mask_does_not_localize_ambiguous_date_only_midnight():
    event_dates = pd.Series(pd.to_datetime(["2025-11-02"]))

    mask = du.observable_mask(event_dates, 1, "2025-11-03T12:00:00-05:00")

    assert mask.tolist() == [True]


def test_observable_mask_uses_cutoff_calendar_date_consistent_with_window_helper():
    event_dates = pd.Series(
        pd.date_range("2025-06-01", periods=3, freq="D", tz="America/Los_Angeles")
    )
    cutoff = "2025-06-03T01:00:00Z"

    mask = du.observable_mask(event_dates, 1, cutoff)

    assert mask.tolist() == [True, True, False]
    assert max(event_dates[mask].dt.date) == du.last_observable_event_date(1, cutoff)


def test_observable_mask_accepts_aware_event_on_ambiguous_local_midnight_day():
    event_dates = pd.Series(
        pd.to_datetime(["2025-11-02 12:00:00"]).tz_localize("America/Havana")
    )

    mask = du.observable_mask(event_dates, 1, "2025-11-03")

    assert mask.tolist() == [True]


def test_window_guards_reject_nat_reference_dates():
    dates = pd.Series(pd.to_datetime(["2025-06-01", "2025-06-20"]))
    with pytest.raises(ValueError, match="data_max_date must be a valid date"):
        du.observable_mask(dates, 7, pd.NaT)
    with pytest.raises(ValueError, match="data_max_date must be a valid date"):
        du.last_observable_event_date(7, pd.NaT)
    with pytest.raises(ValueError, match="data_max_date must be a valid date"):
        du.assert_window_observed("2025-06-20", 7, pd.NaT)


def test_forward_looking_outcome():
    ev = pd.DataFrame(
        {
            "cust": ["a", "a", "a", "b", "b", "c"],
            "t": pd.to_datetime(
                [
                    "2025-06-01 10:00:00",
                    "2025-06-01 10:00:30",
                    "2025-06-05 00:00:00",
                    "2025-06-01 00:00:00",
                    "2025-06-20 00:00:00",
                    "2025-06-25 00:00:00",
                ]
            ),
        },
        index=[10, 11, 12, 13, 14, 15],
    )
    out = du.forward_looking_outcome(ev, "cust", "t", window="7D", min_gap="60s")
    # a@10:00 -> 30s later is a duplicate, but 06-05 qualifies; b@06-01 -> 06-20 too late.
    assert out.loc[10] == 1 and out.loc[11] == 1 and out.loc[12] == 0
    assert out.loc[13] == 0 and out.loc[15] == 0
    guarded = du.forward_looking_outcome(ev, "cust", "t", window="7D", data_max_time="2025-06-26")
    assert pd.isna(guarded.loc[14]) and pd.isna(guarded.loc[15])
    assert guarded.loc[13] == 0
    with pytest.raises(ValueError):
        du.forward_looking_outcome(ev, "cust", "t", window="1h", min_gap="2h")


def test_forward_looking_outcome_marks_missing_entity_or_time_unknown():
    ev = pd.DataFrame(
        {
            "cust": ["a", "a", None, "b", "c"],
            "t": pd.to_datetime(["2025-06-01", "2025-06-02", "2025-06-01", None, "2025-06-01"]),
        }
    )

    out = du.forward_looking_outcome(ev, "cust", "t", data_max_time="2025-06-10")

    assert out.tolist() == [1, 0, pd.NA, pd.NA, 0]
    assert out.dtype == "Int8"
    assert du.repeat_rate(ev, "cust", "t", data_max_time="2025-06-10") == pytest.approx(1 / 3)

    with pytest.raises(ValueError, match="data_max_time must be a valid date"):
        du.forward_looking_outcome(ev, "cust", "t", data_max_time=pd.NaT)


def test_forward_looking_outcome_localizes_naive_cutoff_to_event_timezone():
    ev = pd.DataFrame(
        {
            "cust": ["a", "a"],
            "t": pd.to_datetime(["2025-06-01 10:00:00-07:00", "2025-06-02 09:00:00-07:00"]),
        }
    )

    out = du.forward_looking_outcome(
        ev, "cust", "t", window="1D", data_max_time="2025-06-02 12:00:00"
    )

    assert out.tolist() == [1, pd.NA]


def test_forward_looking_outcome_handles_mixed_offsets_across_dst():
    ev = pd.DataFrame(
        {
            "cust": ["a", "a"],
            "t": ["2026-03-08T01:55:00-08:00", "2026-03-08T03:05:00-07:00"],
        }
    )

    out = du.forward_looking_outcome(
        ev, "cust", "t", window="30min", data_max_time="2026-03-08T04:00:00-07:00"
    )

    assert out.tolist() == [1, 0]


def test_forward_looking_outcome_rejects_mixed_aware_and_naive_events():
    ev = pd.DataFrame(
        {"cust": ["a", "a"], "t": ["2026-03-08T01:55:00-08:00", "2026-03-08 03:05:00"]}
    )

    with pytest.raises(ValueError, match="cannot mix timezone-aware and naive"):
        du.forward_looking_outcome(ev, "cust", "t")


def test_repeat_rate_excludes_unobservable_events():
    ev = pd.DataFrame(
        {
            "cust": [1, 1, 2, 3],
            "t": pd.to_datetime(["2025-06-01", "2025-06-03", "2025-06-01", "2025-06-29"]),
        }
    )
    # Only 06-01 and 06-03 (cust 1) and 06-01 (cust 2) have full windows by 06-30.
    assert du.repeat_rate(ev, "cust", "t", 7, data_max_time="2025-06-30") == pytest.approx(1 / 3)
