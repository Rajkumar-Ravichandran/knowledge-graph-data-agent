"""Significance tests, intervals, change verdicts, p-value adjustment and forecasts."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from spa.analytics import MissingDependency, has_module
from spa.analytics import stats as st


def test_normal_ppf_inverts_sf():
    for p in (0.001, 0.025, 0.3, 0.5, 0.9, 0.999):
        z = st.normal_ppf(p)
        assert 1 - st.normal_sf(z) == pytest.approx(p, abs=1e-8)
    assert st.z_critical(0.95) == pytest.approx(1.959964, abs=1e-5)


@pytest.mark.parametrize("confidence", [0, 1, -0.1, float("nan"), float("inf")])
def test_critical_values_and_intervals_reject_invalid_confidence(confidence):
    for run in (
        lambda: st.z_critical(confidence),
        lambda: st.t_critical(confidence, 10),
        lambda: st.wilson_interval(5, 10, confidence),
    ):
        with pytest.raises(ValueError, match="confidence"):
            run()


def test_wilson_matches_reference_and_handles_edges():
    lo, hi = st.wilson_interval(81, 263)
    assert (lo, hi) == pytest.approx((0.2553, 0.3662), abs=1e-3)
    lo0, hi0 = st.wilson_interval(0, 50)
    assert lo0 == 0.0 and 0 < hi0 < 0.1
    lo1, hi1 = st.wilson_interval(50, 50)
    assert hi1 == 1.0 and 0.9 < lo1 < 1.0
    assert all(math.isnan(v) for v in st.wilson_interval(0, 0))
    with pytest.raises(ValueError):
        st.wilson_interval(5, 3)


@pytest.mark.parametrize("count", [1.5, 1.0, True, float("nan"), float("inf")])
def test_binomial_helpers_reject_non_integer_counts(count):
    with pytest.raises(ValueError, match="counts must be non-negative integers"):
        st.wilson_interval(count, 10)
    with pytest.raises(ValueError, match="counts must be non-negative integers"):
        st.two_proportion_z(count, 10, 2, 10)


def test_wilson_validates_confidence_even_when_sample_is_empty():
    with pytest.raises(ValueError, match="confidence"):
        st.wilson_interval(0, 0, float("nan"))


def test_two_proportion_detects_large_move():
    r = st.two_proportion_z(1760, 2000, 1700, 2000)
    assert r.significant and r.estimate == pytest.approx(-0.03)
    assert r.ci[1] < 0 < 1 - r.ci[0]


def test_two_proportion_zero_counts():
    both_zero = st.two_proportion_z(0, 100, 0, 100)
    assert not both_zero.significant and both_zero.p_value == 1.0
    assert both_zero.ci[0] < 0 < both_zero.ci[1]
    both_one = st.two_proportion_z(100, 100, 100, 100)
    assert not both_one.significant and both_one.p_value == 1.0
    assert both_one.ci[0] < 0 < both_one.ci[1]
    one_zero = st.two_proportion_z(0, 100, 10, 100)
    assert one_zero.significant
    assert one_zero.ci[0] > 0  # hybrid interval stays informative at a zero cell
    empty = st.two_proportion_z(0, 0, 5, 10)
    assert empty.p_value == 1.0 and not empty.significant


@pytest.mark.parametrize("alpha", [0, 1, -0.1, float("nan"), float("inf")])
def test_inference_helpers_reject_invalid_alpha_even_with_insufficient_data(alpha):
    weekly = pd.DataFrame({"week": ["2025-01-05"], "k": [1], "n": [10]})
    calls = (
        lambda: st.two_proportion_z(60, 100, 50, 100, alpha),
        lambda: st.welch_from_summary(10, 2, 10, 11, 2, 10, alpha),
        lambda: st.welch_t([1, 2], [2, 3], alpha),
        lambda: st.proportion_change(1, 10, 2, 10, alpha=alpha),
        lambda: st.mean_change(1, 1, 10, 2, 1, 10, alpha=alpha),
        lambda: st.wow_change(weekly, "k", "n", alpha=alpha),
    )
    for run in calls:
        with pytest.raises(ValueError, match="alpha"):
            run()


def test_welch_summary_and_raw_agree():
    rng = np.random.default_rng(0)
    a, b = rng.normal(10, 2, 200), rng.normal(11.5, 3, 150)
    raw = st.welch_t(a, b)
    summ = st.welch_from_summary(a.mean(), a.std(ddof=1), len(a), b.mean(), b.std(ddof=1), len(b))
    assert raw.p_value == pytest.approx(summ.p_value)
    assert raw.significant
    assert st.welch_t([1.0], [2.0, 3.0]).p_value == 1.0
    const = st.welch_from_summary(5, 0, 10, 5, 0, 10)
    assert not const.significant


@pytest.mark.parametrize("bad_value", [float("inf"), -float("inf")])
def test_welch_raw_rejects_infinite_observations_but_drops_nan(bad_value):
    with pytest.raises(ValueError, match="observations must not contain infinity"):
        st.welch_t([1.0, bad_value], [2.0, 3.0])
    result = st.welch_t([1.0, float("nan"), 3.0], [2.0, 4.0])
    assert math.isfinite(result.estimate)
    assert all(math.isfinite(bound) for bound in result.ci)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ([float("nan"), float("nan")], [1.0, 2.0]),
        ([1.0, 2.0], [float("nan"), float("nan")]),
        ([float("nan")], [float("nan")]),
    ],
)
def test_welch_raw_returns_insufficient_data_when_nan_dropping_empties_a_group(a, b):
    result = st.welch_t(a, b)

    assert math.isnan(result.estimate)
    assert result.p_value == 1.0
    assert not result.significant
    assert result.note == "need at least 2 per group"


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ((float("nan"), 1, 10, 2.0, 1, 10), "means and standard deviations must be finite"),
        ((1.0, float("inf"), 10, 2.0, 1, 10), "means and standard deviations must be finite"),
        ((1.0, -0.1, 10, 2.0, 1, 10), "standard deviations must be non-negative"),
        ((1.0, 1.0, 2.5, 2.0, 1, 10), "sample sizes must be non-negative integers"),
        ((1.0, 1.0, -1, 2.0, 1, 10), "sample sizes must be non-negative integers"),
        ((1.0, 1.0, True, 2.0, 1, 10), "sample sizes must be non-negative integers"),
    ],
)
def test_welch_summary_rejects_invalid_inputs(values, message):
    with pytest.raises(ValueError, match=message):
        st.welch_from_summary(*values)


def test_bootstrap_ci_covers_mean_and_ratio():
    rng = np.random.default_rng(1)
    x = rng.normal(5, 1, 400)
    r = st.bootstrap_ci(x, n_boot=500)
    assert r.ci[0] < 5 < r.ci[1]
    assert r.se == pytest.approx(1 / math.sqrt(400), rel=0.25)
    pairs = np.column_stack([rng.binomial(10, 0.3, 300), np.full(300, 10)])
    ratio = st.bootstrap_ci(pairs, statistic=lambda m: m[:, 0].sum() / m[:, 1].sum(), n_boot=300)
    assert ratio.ci[0] < 0.3 < ratio.ci[1]
    d = st.bootstrap_diff_ci(rng.normal(0, 1, 300), rng.normal(1, 1, 300), n_boot=300)
    assert d.ci[0] > 0
    basic = st.bootstrap_ci(x, n_boot=200, method="basic")
    assert basic.ci[0] < basic.estimate < basic.ci[1]


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), -float("inf")])
def test_bootstrap_helpers_reject_non_finite_observations(bad_value):
    with pytest.raises(ValueError, match="observations must be finite"):
        st.bootstrap_ci([1.0, bad_value, 3.0], n_boot=20)
    with pytest.raises(ValueError, match="observations must be finite"):
        st.bootstrap_diff_ci([1.0, 2.0], [bad_value, 3.0], n_boot=20)


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), -float("inf")])
def test_bootstrap_ci_rejects_non_finite_statistic_estimates_and_replicates(bad_value):
    with pytest.raises(ValueError, match="statistic results must be finite"):
        st.bootstrap_ci([1.0, 2.0], statistic=lambda _: bad_value, n_boot=20)

    calls = 0

    def bad_on_replicate(sample):
        nonlocal calls
        calls += 1
        return float(np.mean(sample)) if calls == 1 else bad_value

    with pytest.raises(ValueError, match="statistic results must be finite"):
        st.bootstrap_ci([1.0, 2.0], statistic=bad_on_replicate, n_boot=20)


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), -float("inf")])
def test_bootstrap_diff_ci_rejects_non_finite_statistic_estimates_and_replicates(bad_value):
    with pytest.raises(ValueError, match="statistic results must be finite"):
        st.bootstrap_diff_ci([1.0, 2.0], [2.0, 3.0], statistic=lambda _: bad_value, n_boot=20)

    calls = 0

    def bad_on_replicate(sample):
        nonlocal calls
        calls += 1
        return float(np.mean(sample)) if calls <= 2 else bad_value

    with pytest.raises(ValueError, match="statistic results must be finite"):
        st.bootstrap_diff_ci([1.0, 2.0], [2.0, 3.0], statistic=bad_on_replicate, n_boot=20)


def test_bootstrap_diff_ci_rejects_overflowing_difference_of_finite_statistics():
    def statistic(sample):
        return 1e308 if sample.mean() > 2.5 else -1e308

    with pytest.raises(ValueError, match="statistic results must be finite"):
        st.bootstrap_diff_ci([1.0, 2.0], [3.0, 4.0], statistic=statistic, n_boot=20)


@pytest.mark.parametrize(
    ("options", "field"),
    [
        ({"n_boot": 0}, "n_boot"),
        ({"n_boot": 1}, "n_boot"),
        ({"n_boot": 2.5}, "n_boot"),
        ({"n_boot": True}, "n_boot"),
        ({"confidence": 0}, "confidence"),
        ({"confidence": 1}, "confidence"),
        ({"confidence": float("nan")}, "confidence"),
        ({"confidence": float("inf")}, "confidence"),
        ({"method": "bca"}, "method"),
    ],
)
def test_bootstrap_helpers_reject_invalid_options(options, field):
    for run in (
        lambda: st.bootstrap_ci([1.0, 2.0], **options),
        lambda: st.bootstrap_diff_ci([1.0, 2.0], [2.0, 3.0], **options),
    ):
        with pytest.raises(ValueError, match=field):
            run()


@pytest.mark.parametrize(
    ("direction", "expected"),
    [("higher_better", "worsened"), ("lower_better", "improved"), ("neutral", "decreased")],
)
def test_change_verdict_is_direction_aware(direction, expected):
    r = st.proportion_change(880, 1000, 800, 1000, direction=direction)
    assert r.verdict == expected


def test_change_noise_and_insufficient_data():
    assert st.proportion_change(70, 100, 67, 100).verdict == "no_significant_change"
    assert st.proportion_change(5, 10, 9, 10).verdict == "insufficient_data"
    m = st.mean_change(10.0, 3.0, 500, 9.0, 3.0, 500, direction="lower_better")
    assert m.verdict == "improved"


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ((float("nan"), 1.0, 10, 2.0, 1.0, 10), "means and standard deviations must be finite"),
        ((1.0, -1.0, 10, 2.0, 1.0, 10), "standard deviations must be non-negative"),
        ((1.0, 1.0, -1, 2.0, 1.0, 10), "sample sizes must be non-negative integers"),
    ],
)
def test_mean_change_rejects_invalid_summaries_even_below_minimum_volume(values, message):
    with pytest.raises(ValueError, match=message):
        st.mean_change(*values)


@pytest.mark.parametrize("min_n", [-1, 1.5, True])
def test_change_helpers_reject_invalid_minimum_sample_size(min_n):
    weekly = pd.DataFrame({"week": ["2025-01-05"], "k": [1], "n": [10]})
    calls = (
        lambda: st.proportion_change(1, 10, 2, 10, min_n=min_n),
        lambda: st.mean_change(1.0, 1.0, 10, 2.0, 1.0, 10, min_n=min_n),
        lambda: st.wow_change(weekly, "k", "n", min_n=min_n),
    )
    for run in calls:
        with pytest.raises(ValueError, match="min_n must be a non-negative integer"):
            run()


def test_rate_change_helpers_reject_fractional_counts_before_insufficient_data():
    with pytest.raises(ValueError, match="counts must be non-negative integers"):
        st.proportion_change(1.5, 10, 2, 10)

    weekly = pd.DataFrame(
        {"week": ["2025-01-05", "2025-01-12"], "k": [1.5, 2.0], "n": [10.0, 10.0]}
    )
    with pytest.raises(ValueError, match="weekly counts must be finite non-negative integers"):
        st.wow_change(weekly, "k", "n")


def test_change_helpers_reject_unknown_direction_even_without_enough_data():
    with pytest.raises(ValueError, match="unknown direction"):
        st.proportion_change(1, 10, 2, 10, direction="sideways")
    with pytest.raises(ValueError, match="unknown direction"):
        st.mean_change(1, 1, 10, 2, 1, 10, direction="sideways")
    weekly = pd.DataFrame({"week": ["2025-01-05"], "k": [1], "n": [10]})
    with pytest.raises(ValueError, match="unknown direction"):
        st.wow_change(weekly, "k", "n", direction="sideways")


def test_wow_change_uses_last_two_weeks():
    weekly = pd.DataFrame(
        {
            "week": ["2025-01-05", "2025-01-12", "2025-01-19"],
            "k": [700, 710, 600],
            "n": [1000, 1000, 1000],
        }
    )
    r = st.wow_change(weekly, "k", "n", direction="higher_better")
    assert r.prior == pytest.approx(0.71) and r.current == pytest.approx(0.60)
    assert r.verdict == "worsened"
    assert st.wow_change(weekly.head(1), "k", "n").verdict == "insufficient_data"


def test_wow_change_rejects_a_gap_between_the_last_two_weeks():
    weekly = pd.DataFrame(
        {
            "week": ["2025-01-05", "2025-01-19"],
            "k": [700, 600],
            "n": [1000, 1000],
        }
    )

    with pytest.raises(ValueError, match="last two weekly buckets must be consecutive"):
        st.wow_change(weekly, "k", "n")


def test_wow_change_rejects_rows_without_a_week_label():
    weekly = pd.DataFrame({"week": ["2025-01-05", None], "k": [700, 600], "n": [1000, 1000]})

    with pytest.raises(ValueError, match="week labels must be present and date-like"):
        st.wow_change(weekly, "k", "n")


def test_wow_change_requires_the_configured_week_start_day():
    weekly = pd.DataFrame(
        {"week": ["2025-01-06", "2025-01-13"], "k": [700, 600], "n": [1000, 1000]}
    )

    with pytest.raises(ValueError, match="week labels must use Sunday-start dates"):
        st.wow_change(weekly, "k", "n")


def test_wow_change_accepts_integral_float_counts():
    weekly = pd.DataFrame(
        {
            "week": ["2025-01-05", "2025-01-12"],
            "k": [10.0, 20.0],
            "n": [100.0, 100.0],
        }
    )

    result = st.wow_change(weekly, "k", "n", min_n=1)

    assert result.prior == pytest.approx(0.1)
    assert result.current == pytest.approx(0.2)
    assert result.test is not None


@pytest.mark.parametrize("bad_count", [float("nan"), float("inf"), 1.5, -1.0])
def test_wow_change_rejects_missing_or_non_integer_row_counts(bad_count):
    weekly = pd.DataFrame(
        {
            "week": ["2025-01-05", "2025-01-05", "2025-01-12"],
            "k": [1.0, bad_count, 2.0],
            "n": [10.0, 10.0, 10.0],
        }
    )

    with pytest.raises(ValueError, match="weekly counts must be finite non-negative integers"):
        st.wow_change(weekly, "k", "n")


def test_adjust_pvalues_known_values():
    p = [0.01, 0.04, 0.03, 0.005]
    assert st.adjust_pvalues(p, "bonferroni") == pytest.approx([0.04, 0.16, 0.12, 0.02])
    assert st.adjust_pvalues(p, "holm") == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert st.adjust_pvalues(p, "fdr_bh") == pytest.approx([0.02, 0.04, 0.04, 0.02])
    if has_module("statsmodels"):
        from statsmodels.stats.multitest import multipletests

        rng = np.random.default_rng(2)
        q = rng.random(30) ** 3
        for ours, theirs in (("holm", "holm"), ("fdr_bh", "fdr_bh")):
            assert st.adjust_pvalues(q, ours) == pytest.approx(multipletests(q, method=theirs)[1])
    assert st.reject(p, 0.05, "holm").tolist() == [True, False, False, True]
    assert len(st.adjust_pvalues([])) == 0
    with pytest.raises(ValueError):
        st.adjust_pvalues([0.5], "nope")


@pytest.mark.parametrize(
    "p_values",
    [[float("nan")], [float("inf")], [-float("inf")], [-0.01], [1.01]],
)
def test_adjust_pvalues_rejects_non_finite_or_out_of_range_inputs(p_values):
    with pytest.raises(ValueError, match="p-values must be finite"):
        st.adjust_pvalues(p_values)


def test_adjust_pvalues_requires_one_dimension_and_valid_method_even_when_empty():
    with pytest.raises(ValueError, match="one-dimensional"):
        st.adjust_pvalues([[0.01, 0.02]])
    with pytest.raises(ValueError, match="method"):
        st.adjust_pvalues([], "nope")


@pytest.mark.parametrize("alpha", [0, 1, -0.1, float("nan"), float("inf")])
def test_reject_requires_valid_alpha(alpha):
    with pytest.raises(ValueError, match="alpha"):
        st.reject([0.01, 0.05], alpha=alpha)


def _daily(days=70, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-03-01", periods=days, freq="D")
    weekly = np.where(idx.day_of_week >= 5, 50.0, 100.0)
    return pd.Series(weekly + rng.normal(0, 3, days), index=idx)


def test_seasonal_naive_forecast_to_month_end():
    s = _daily()  # through 2025-05-09
    r = st.forecast_to_period_end(s, "2025-05-31")
    assert r.days_remaining == 22 and r.days_observed == 9
    expected = s["2025-05-01":].sum() + 22 * (5 * 100 + 2 * 50) / 7
    assert r.projected_total == pytest.approx(expected, rel=0.03)
    lo, hi = r.projected_interval
    assert lo < r.projected_total < hi
    assert (r.forecast["upper"] >= r.forecast["lower"]).all()


def test_ses_and_period_already_complete():
    s = _daily()
    r = st.forecast_to_period_end(s, "2025-05-15", method="ses")
    assert r.days_remaining == 6
    done = st.forecast_to_period_end(s, "2025-05-09")
    assert done.days_remaining == 0 and done.projected_total == pytest.approx(done.observed_total)
    with pytest.raises(ValueError):
        st.forecast_to_period_end(s.head(5), "2025-05-31")


def test_ets_forecast_or_clear_error():
    s = _daily()
    if has_module("statsmodels"):
        r = st.forecast_to_period_end(s, "2025-05-31", method="ets")
        assert r.projected_total == pytest.approx(s["2025-05-01":].sum() + 22 * 600 / 7, rel=0.05)
    else:
        with pytest.raises(MissingDependency, match="statsmodels"):
            st.forecast_to_period_end(s, "2025-05-31", method="ets")


def test_forecast_ignores_gap_days_before_period_start():
    """Data ending 2025-05-09 projected for June: May 10-31 are forecast to carry the season
    forward, but must not be counted in June's total."""
    s = _daily()
    june = st.forecast_to_period_end(s, "2025-06-30", period_start="2025-06-01")
    assert june.days_remaining == 30 and june.days_observed == 0
    assert june.forecast["date"].min() == pd.Timestamp("2025-06-01")
    assert june.projected_total == pytest.approx(30 * 600 / 7, rel=0.03)


@pytest.mark.parametrize("position", [-1, -8])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_forecast_rejects_non_finite_observations(position, value):
    s = _daily()
    s.iloc[position] = value

    with pytest.raises(ValueError, match="forecast values must be finite"):
        st.forecast_to_period_end(s, "2025-05-31")


@pytest.mark.parametrize("season_length", [0, -1, 1.5, True])
def test_forecast_rejects_invalid_season_length(season_length):
    with pytest.raises(ValueError, match="season_length must be a positive integer"):
        st.forecast_to_period_end(_daily(), "2025-05-31", season_length=season_length)


def test_forecast_validates_method_period_and_input_index_before_short_circuiting():
    s = _daily()
    with pytest.raises(ValueError, match="method must be"):
        st.forecast_to_period_end(s, "2025-05-09", method="unknown")
    with pytest.raises(ValueError, match="period_start must be on or before period_end"):
        st.forecast_to_period_end(s, "2025-05-09", period_start="2025-05-10")
    with pytest.raises(ValueError, match="at least one observation"):
        st.forecast_to_period_end(pd.Series(dtype=float), "2025-05-31")
    with pytest.raises(ValueError, match="valid dates"):
        st.forecast_to_period_end(
            pd.Series([1.0, 2.0], index=[pd.Timestamp("2025-05-01"), pd.NaT]),
            "2025-05-31",
        )


@pytest.mark.parametrize(
    ("period_end", "period_start"),
    [(pd.NaT, None), ("2025-05-31", pd.NaT)],
)
def test_forecast_rejects_nat_period_bounds(period_end, period_start):
    with pytest.raises(ValueError, match="forecast period dates must be valid"):
        st.forecast_to_period_end(_daily(), period_end, period_start=period_start)


def test_forecast_rejects_series_with_no_observations_by_period_end():
    future_only = pd.Series(
        [10.0] * 30,
        index=pd.date_range("2025-05-01", periods=30),
    )

    with pytest.raises(ValueError, match="no observations on or before period_end"):
        st.forecast_to_period_end(future_only, "2025-04-30", period_start="2025-04-01")
