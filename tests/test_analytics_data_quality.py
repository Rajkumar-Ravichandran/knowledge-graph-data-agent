"""Data-quality detectors: freshness, nulls, duplicates, volume anomalies, test-record leakage."""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
import pytest

from spa.analytics import data_quality as dq
from spa.data.generate import Config, build_tables


@pytest.fixture(scope="module")
def demo_tables():
    return build_tables(Config())


def test_freshness_grades():
    assert dq.check_freshness("2025-06-10", "2025-06-11").status == "pass"
    assert dq.check_freshness("2025-06-08", "2025-06-11").status == "warn"
    stale = dq.check_freshness("2025-05-01", "2025-06-11")
    assert stale.status == "fail" and stale.value == 41
    assert dq.check_freshness(None, "2025-06-11").status == "fail"
    assert dq.check_freshness("2025-06-12", "2025-06-11").status == "warn"


def test_freshness_from_sql_with_duckdb():
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t AS SELECT DATE '2025-03-01' + CAST(i AS INTEGER) AS d FROM range(10) r(i)"
    )
    r = dq.freshness_from_sql(lambda sql: con.execute(sql).fetchdf(), "t", "d", "2025-03-11")
    assert r.status == "pass" and r.value == 1
    with pytest.raises(ValueError):
        dq.freshness_from_sql(
            lambda sql: con.execute(sql).fetchdf(), "t; DROP TABLE t", "d", "2025-03-11"
        )


def test_null_rates():
    df = pd.DataFrame({"a": [1, None, 3, 4], "b": [1, 2, 3, 4]})
    res = {r.check: r for r in dq.null_rates(df, ["a", "b", "zz"], max_rate=0.1)}
    assert res["nulls:a"].status == "fail" and res["nulls:a"].value == pytest.approx(0.25)
    assert res["nulls:b"].ok
    assert res["nulls:zz"].status == "fail"
    lenient = dq.null_rates(df, ["a"], max_rate=0.3, warn_rate=0.1)[0]
    assert lenient.status == "warn"


def test_null_rates_empty_data_does_not_pass():
    result = dq.null_rates(pd.DataFrame(columns=["value"]), ["value"])[0]

    assert result.status == "fail"
    assert result.detail == "no rows available to measure null rate"


@pytest.mark.parametrize("rate", [-0.1, 1.1, np.inf, np.nan, True, "0.5"])
def test_null_rates_rejects_invalid_thresholds(rate):
    with pytest.raises(ValueError, match="max_rate must be a finite number between 0 and 1"):
        dq.null_rates(pd.DataFrame({"a": [1]}), max_rate=rate)
    with pytest.raises(ValueError, match="warn_rate must be a finite number between 0 and 1"):
        dq.null_rates(pd.DataFrame({"a": [1]}), max_rate=0.5, warn_rate=rate)


def test_null_rates_rejects_unreachable_warning_threshold():
    with pytest.raises(ValueError, match="warn_rate must be less than or equal to max_rate"):
        dq.null_rates(pd.DataFrame({"a": [1]}), max_rate=0.2, warn_rate=0.3)


def test_duplicate_keys():
    df = pd.DataFrame({"id": [1, 2, 2, 3, 3, 3], "v": range(6)})
    r = dq.duplicate_keys(df, ["id"])
    assert r.status == "fail" and r.value == 3
    assert r.data.iloc[0]["id"] == 3 and r.data.iloc[0]["rows"] == 3
    assert dq.duplicate_keys(df.drop_duplicates("id"), ["id"]).ok


def test_duplicate_keys_empty_data_does_not_pass():
    result = dq.duplicate_keys(pd.DataFrame(columns=["id"]), ["id"])

    assert result.status == "fail"
    assert result.detail == "no rows available to check key uniqueness"


def test_duplicate_keys_reports_groups_with_missing_key_values():
    df = pd.DataFrame({"id": [None, None], "value": ["first", "second"]})

    result = dq.duplicate_keys(df, ["id"])

    assert result.status == "fail"
    assert result.value == 1
    assert len(result.data) == 1
    assert pd.isna(result.data.iloc[0]["id"])
    assert result.data.iloc[0]["rows"] == 2


def test_numeric_profile_checks_bounds_and_robust_outliers():
    frame = pd.DataFrame({"amount": [10, 11, 12, 13, 14, 1000, -5]})

    result = dq.numeric_profile(frame, "amount", minimum=0, maximum=100)

    assert result.status == "fail"
    assert result.value["below_minimum"] == 1
    assert result.value["above_maximum"] == 1
    assert result.value["outliers"] == 1
    assert set(result.data["reason"]) == {"outside bounds", "robust outlier"}


def test_numeric_profile_reports_invalid_and_constant_values():
    invalid = dq.numeric_profile(pd.DataFrame({"x": [1, None, "bad", np.inf]}), "x")
    constant = dq.numeric_profile(pd.DataFrame({"x": [4, 4, 4]}), "x")

    assert invalid.status == "fail"
    assert invalid.value["missing_or_invalid"] == 3
    assert constant.status == "pass"
    assert constant.value["outliers"] == 0
    assert constant.value["outlier_method"] == "constant"


def test_numeric_profile_uses_iqr_when_mad_is_zero():
    frame = pd.DataFrame({"x": [0, 0, 0, 0, 0, 1, 2, 3, 1000]})

    result = dq.numeric_profile(frame, "x")

    assert result.status == "warn"
    assert result.value["mad"] == 0
    assert result.value["outlier_method"] == "interquartile_range"
    assert result.value["outliers"] == 1


def test_numeric_profile_warns_when_no_robust_scale_is_available():
    frame = pd.DataFrame({"x": [0] * 99 + [1000]})

    result = dq.numeric_profile(frame, "x")

    assert result.status == "warn"
    assert result.value["outliers"] == 0
    assert result.value["outlier_method"] == "not_evaluable"
    assert result.value["outlier_evaluable"] is False
    assert "not evaluable" in result.detail


def test_numeric_profile_reports_when_outlier_check_is_disabled():
    result = dq.numeric_profile(pd.DataFrame({"x": [0] * 99 + [1000]}), "x", outlier_z=None)

    assert result.status == "pass"
    assert result.value["outlier_method"] == "disabled"
    assert result.value["outlier_evaluable"] is None
    assert "outlier check disabled" in result.detail


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"minimum": np.inf}, "minimum must be a finite number or None"),
        ({"minimum": 2, "maximum": 1}, "minimum must be less than or equal to maximum"),
        ({"outlier_z": 0}, "outlier_z must be a finite positive number or None"),
    ],
)
def test_numeric_profile_rejects_invalid_rules(kwargs, message):
    with pytest.raises(ValueError, match=message):
        dq.numeric_profile(pd.DataFrame({"x": [1]}), "x", **kwargs)


def test_run_checks_accepts_explicit_numeric_bounds():
    report = dq.run_checks(
        pd.DataFrame({"amount": [1, 2, 200]}),
        flag_column=None,
        volume=False,
        numeric_bounds={"amount": (0, 100)},
    )

    assert report.status == "fail"
    assert report.to_frame().iloc[0]["check"] == "numeric:amount"


def test_volume_detects_planted_outage_spike_and_survey_gap(demo_tables):
    contacts = demo_tables["contacts"]
    r = dq.volume_anomalies(contacts, "contact_date")
    spikes = r.data[r.data["kind"] == "spike"]["date"].dt.strftime("%Y-%m-%d").tolist()
    assert any("2025-10-06" <= d <= "2025-10-12" for d in spikes)
    surveys = demo_tables["surveys"]
    g = dq.volume_anomalies(surveys, "response_date", end="2025-12-31")
    gaps = g.data[g.data["kind"] == "gap"]["date"].dt.strftime("%Y-%m-%d").tolist()
    assert {"2025-12-01", "2025-12-02", "2025-12-03"} <= set(gaps)
    assert g.status == "fail"


def test_volume_quiet_series_passes():
    rng = np.random.default_rng(0)
    days = pd.date_range("2025-01-01", periods=120, freq="D")
    df = pd.DataFrame({"d": np.repeat(days, rng.poisson(200, len(days)))})
    assert dq.volume_anomalies(df, "d").status == "pass"


def test_volume_empty_input_needs_explicit_date_range():
    df = pd.DataFrame({"d": pd.to_datetime([])})

    unbounded = dq.volume_anomalies(df, "d")
    assert unbounded.status == "warn"
    assert unbounded.detail == "no rows or date range available"

    bounded = dq.volume_anomalies(df, "d", start="2025-01-01", end="2025-01-03")
    assert bounded.status == "pass"
    assert bounded.value == 0


def test_volume_anomalies_normalizes_time_in_date_bounds():
    dates = pd.date_range("2025-01-01", periods=35, freq="D")
    df = pd.DataFrame({"d": dates.repeat(10)})

    result = dq.volume_anomalies(df, "d", start="2025-01-29T18:30:00", end="2025-02-04T23:59:00")

    assert result.status == "pass"
    assert result.value == 0


@pytest.mark.parametrize("window", [True, False, 0, 1, 2, 3.5])
def test_volume_anomalies_rejects_invalid_windows(window):
    with pytest.raises(ValueError, match="window must be an integer of at least 3"):
        dq.volume_anomalies(pd.DataFrame({"d": ["2025-01-01"]}), "d", window=window)


@pytest.mark.parametrize("threshold", [0, -1, np.inf, np.nan, True])
def test_volume_anomalies_rejects_invalid_z_thresholds(threshold):
    with pytest.raises(ValueError, match="z_threshold must be a finite positive number"):
        dq.volume_anomalies(pd.DataFrame({"d": ["2025-01-01"]}), "d", z_threshold=threshold)


@pytest.mark.parametrize("minimum", [-1, np.inf, np.nan, True])
def test_volume_anomalies_rejects_invalid_gap_expectations(minimum):
    with pytest.raises(
        ValueError, match="min_expected_for_gap must be a finite non-negative number"
    ):
        dq.volume_anomalies(pd.DataFrame({"d": ["2025-01-01"]}), "d", min_expected_for_gap=minimum)


def test_volume_anomalies_rejects_invalid_date_ranges():
    df = pd.DataFrame({"d": ["2025-01-01"]})
    with pytest.raises(ValueError, match="start and end must be valid calendar dates"):
        dq.volume_anomalies(df, "d", start="not-a-date", end="2025-01-02")
    with pytest.raises(ValueError, match="start must be on or before end"):
        dq.volume_anomalies(df, "d", start="2025-01-03", end="2025-01-02")


def test_test_record_leakage(demo_tables):
    contacts = demo_tables["contacts"]
    leaked = dq.test_record_leakage(contacts, text_columns=[])
    assert leaked.status == "fail" and leaked.value == int(contacts["is_test"].sum())
    clean = contacts[~contacts["is_test"]]
    assert dq.test_record_leakage(clean, text_columns=[]).ok
    people = pd.DataFrame(
        {
            "email": ["a@corp.io", "qa_bot@corp.io", "x@example.com"],  # scan:allow
            "name": ["Ann", "Bob", "Test user"],
        }
    )
    r = dq.test_record_leakage(people, flag_column=None)
    assert r.value == 2
    assert dq.test_record_leakage(people, flag_column=None, max_rate=0.9).ok


def test_test_record_leakage_parses_textual_boolean_flags():
    frame = pd.DataFrame(
        {"is_test": [False, "false", "0", "no", None, np.nan, pd.NA, True, "yes", 1]}
    )

    result = dq.test_record_leakage(frame, text_columns=[])

    assert result.value == 3
    assert result.status == "fail"


def test_test_record_leakage_empty_patterns_disable_text_matching():
    frame = pd.DataFrame({"comment": ["ordinary customer note", "another ordinary note"]})

    result = dq.test_record_leakage(frame, flag_column=None, patterns=[])

    assert result.status == "pass"
    assert result.value == 0
    assert result.data is None


def test_test_record_leakage_empty_data_does_not_pass():
    result = dq.test_record_leakage(pd.DataFrame(columns=["is_test"]), text_columns=[])

    assert result.status == "fail"
    assert result.detail == "no rows available to check test-record leakage"


def test_test_record_leakage_empty_patterns_still_checks_flag_column():
    frame = pd.DataFrame({"is_test": [False, True], "comment": ["ordinary", "ordinary"]})

    result = dq.test_record_leakage(frame, patterns=[])

    assert result.status == "fail"
    assert result.value == 1


@pytest.mark.parametrize("value", ["unknown", 2, np.inf])
def test_test_record_leakage_rejects_ambiguous_flag_values(value):
    with pytest.raises(ValueError, match="test flag values"):
        dq.test_record_leakage(pd.DataFrame({"is_test": [value]}), text_columns=[])


@pytest.mark.parametrize("rate", [-0.1, 1.1, np.inf, np.nan, True, "0.5"])
def test_test_record_leakage_rejects_invalid_thresholds(rate):
    with pytest.raises(ValueError, match="max_rate must be a finite number between 0 and 1"):
        dq.test_record_leakage(pd.DataFrame(), max_rate=rate)


def test_run_checks_report(demo_tables):
    contacts = demo_tables["contacts"]
    rep = dq.run_checks(
        contacts,
        date_column="contact_date",
        as_of="2026-01-01",
        keys=["contact_id"],
        required_columns=["topic", "channel"],
    )
    frame = rep.to_frame()
    assert set(frame["check"]) >= {"freshness", "duplicates:contact_id", "test_records"}
    assert rep.status == "fail"  # test rows are present in the raw table
    assert "| test_records | fail |" in rep.to_markdown()


def test_run_checks_rejects_empty_results_instead_of_reporting_false_passes():
    empty = pd.DataFrame(columns=["contact_id", "topic", "is_test"])

    report = dq.run_checks(empty, keys=["contact_id"], required_columns=["topic"])

    assert report.status == "fail"
    assert report.to_frame().to_dict("records") == [
        {
            "check": "row_count",
            "status": "fail",
            "value": 0,
            "detail": "no rows available for data-quality checks",
        }
    ]


def test_sql_checks_on_kg_tables_pass_the_query_contract(graph):
    from spa.sql.contract import check_contract

    seen: list[str] = []

    def run(sql: str) -> pd.DataFrame:
        seen.append(sql)
        res = check_contract(sql, graph)
        assert res.ok, (sql, res.errors)
        return pd.DataFrame({"max_date": [pd.Timestamp("2025-03-10")], "contact_id": [1]})

    r = dq.freshness_from_sql(run, "contacts", "contact_date", "2025-03-11", graph=graph)
    assert r.status == "pass"
    assert "c.contact_date" in seen[0] and "c.is_test = FALSE" in seen[0]
    report = dq.run_table_checks(
        run, "contacts", numeric_bounds={"contact_id": (1, 1)}, limit=10, graph=graph
    )
    assert seen[1] == "SELECT * FROM contacts c WHERE (c.is_test = FALSE) LIMIT 10"
    numeric = next(result for result in report.results if result.check == "numeric:contact_id")
    assert numeric.status == "pass"
    for invalid_limit in (0, -1, 1.5, True, "10"):
        with pytest.raises(ValueError, match="limit must be a positive integer or None"):
            dq.run_table_checks(run, "contacts", limit=invalid_limit, graph=graph)
    assert len(seen) == 2


def test_run_table_checks_fails_when_query_returns_no_rows(graph):
    from spa.sql.contract import check_contract

    def run(sql: str) -> pd.DataFrame:
        result = check_contract(sql, graph)
        assert result.ok, result.errors
        return pd.DataFrame(columns=["contact_id", "is_test"])

    report = dq.run_table_checks(run, "contacts", limit=10, graph=graph)

    assert report.status == "fail"
    assert report.results[0].check == "row_count"
    assert report.results[0].value == 0


def test_sql_checks_group_each_mandatory_filter_before_and(graph):
    import copy

    from spa.sql.contract import check_contract

    g = copy.copy(graph)
    g.nodes = dict(graph.nodes)
    node = copy.copy(graph.nodes["contacts"])
    node.meta = {
        **node.meta,
        "mandatory_filters": [
            {"column": "is_test", "sql": "c.is_test = FALSE OR c.transferred = TRUE"},
            {"column": "channel", "sql": "c.channel <> 'test'"},
        ],
    }
    g.nodes["contacts"] = node

    seen: list[str] = []

    def run(sql: str) -> pd.DataFrame:
        seen.append(sql)
        result = check_contract(sql, g)
        assert result.ok, result.errors
        return pd.DataFrame({"contact_id": [1]})

    dq.run_table_checks(run, "contacts", limit=10, graph=g)

    assert seen == [
        "SELECT * FROM contacts c WHERE (c.is_test = FALSE OR c.transferred = TRUE) "
        "AND (c.channel <> 'test') LIMIT 10"
    ]
