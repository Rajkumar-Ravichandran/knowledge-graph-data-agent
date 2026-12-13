"""Causal estimators recover effects planted in simulated data; the Modeling Brief gate holds."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from spa.analytics import causal as ca
from spa.analytics import has_module


def brief(method: str, **kw) -> ca.ModelingBrief:
    defaults = dict(
        question="Does the change move the outcome?",
        estimand="ATT",
        method=method,
        treatment="d",
        outcome="y",
        assumptions=["stated for the test"],
    )
    if method in ("did", "event_study", "staggered_did"):
        defaults.update(unit="unit", time="t")
    defaults.update(kw)
    return ca.ModelingBrief(**defaults).confirm(by="tester")


def panel(n_units=200, n_periods=10, effect=2.0, start=5, pretrend=0.0, seed=0):
    rng = np.random.default_rng(seed)
    units = np.repeat(np.arange(n_units), n_periods)
    t = np.tile(np.arange(n_periods), n_units)
    treated_unit = units < n_units // 2
    alpha = rng.normal(0, 2, n_units)[units]
    lam = np.linspace(0, 3, n_periods)[t]
    d = (treated_unit & (t >= start)).astype(float)
    y = alpha + lam + effect * d + pretrend * treated_unit * t + rng.normal(0, 1, len(t))
    cohort = np.where(treated_unit, float(start), np.nan)
    return pd.DataFrame({"unit": units, "t": t, "d": d, "y": y, "cohort": cohort})


# --- gate ---------------------------------------------------------------------


def test_estimators_refuse_without_confirmed_brief():
    df = panel()
    with pytest.raises(ca.BriefNotConfirmed):
        ca.did_twfe(df, brief=None)
    draft = ca.ModelingBrief(
        "q", "ATT", "did", "d", "y", ["parallel trends"], unit="unit", time="t"
    )
    with pytest.raises(ca.BriefNotConfirmed):
        ca.did_twfe(df, brief=draft)
    assert "NOT CONFIRMED" in draft.to_markdown()
    with pytest.raises(ca.BriefMismatch):
        ca.did_twfe(df, brief=brief("psm", covariates=["t"]))
    with pytest.raises(ca.BriefMismatch):
        ca.did_twfe(df, brief=brief("did"), outcome="other")


def test_brief_confirmation_requires_fields():
    with pytest.raises(ca.BriefNotConfirmed, match="assumptions"):
        ca.ModelingBrief("q", "ATT", "iv", "d", "y").confirm(by="x")
    with pytest.raises(ca.BriefNotConfirmed, match="unit and time"):
        ca.ModelingBrief("q", "ATT", "did", "d", "y", ["pt"]).confirm(by="x")
    with pytest.raises(ca.BriefNotConfirmed):
        ca.ModelingBrief("q", "ATT", "bogus", "d", "y", ["a"]).confirm(by="x")
    b = brief("iv")
    assert b.confirmed and b.confirmed_by == "tester" and b.confirmed_at
    assert "confirmed by tester" in b.to_markdown()


# --- DiD and event study ------------------------------------------------------


def test_did_twfe_recovers_effect():
    r = ca.did_twfe(panel(effect=2.0), brief=brief("did"))
    assert r.estimate == pytest.approx(2.0, abs=0.2)
    assert r.ci[0] < 2.0 < r.ci[1]
    assert r.significant and r.details["n_units"] == 200


@pytest.mark.parametrize("method", ["did", "psm"])
@pytest.mark.parametrize(
    ("invalid_treatment", "message"),
    [
        ("nonbinary", "only 0 and 1"),
        ("one_class", r"both control \(0\) and treated \(1\)"),
    ],
)
def test_binary_estimators_reject_invalid_treatment_samples(method, invalid_treatment, message):
    if method == "did":
        data = panel(n_units=20, n_periods=6, start=3)
        if invalid_treatment == "nonbinary":
            data.loc[0, "d"] = 2.0
        else:
            data["d"] = 0.0
    else:
        rng = np.random.default_rng(11)
        treatment = np.tile([0.0, 1.0], 60)
        if invalid_treatment == "nonbinary":
            treatment[0] = 2.0
        else:
            treatment[:] = 0.0
        x = rng.normal(size=len(treatment))
        data = pd.DataFrame({"d": treatment, "y": 1.5 * treatment + x, "x": x})
    with pytest.raises(ValueError, match=message):
        if method == "did":
            ca.did_twfe(data, brief=brief("did"))
        else:
            ca.psm_att(data, brief=brief("psm", covariates=["x"]), caliper=None)


def test_did_null_effect_not_significant():
    r = ca.did_twfe(panel(effect=0.0, seed=4), brief=brief("did"))
    assert abs(r.estimate) < 0.2


def test_event_study_flat_pre_and_post_effect():
    es = ca.event_study(
        panel(effect=2.0, seed=1), brief=brief("event_study"), cohort="cohort", leads=3, lags=3
    )
    c = es.coefficients.set_index("rel_time")
    assert c.loc[-1, "estimate"] == 0.0
    assert c.loc[[0, 1, 2], "estimate"].to_numpy() == pytest.approx([2, 2, 2], abs=0.35)
    assert c.loc[[-3, -2], "estimate"].abs().max() < 0.35
    assert es.pretrends_ok


def test_event_study_flags_pretrend():
    es = ca.event_study(
        panel(effect=2.0, pretrend=0.4, seed=2),
        brief=brief("event_study"),
        cohort="cohort",
        leads=4,
        lags=3,
    )
    assert es.pretrend_p < 0.01 and not es.pretrends_ok


@pytest.mark.parametrize("invalid_outcome", [np.inf, -np.inf])
def test_event_study_rejects_infinite_outcomes(invalid_outcome):
    df = panel(n_units=60, n_periods=8, start=4)
    df.loc[df.index[0], "y"] = invalid_outcome

    with pytest.raises(ValueError, match="outcome column 'y' must contain only finite values"):
        ca.event_study(df, brief=brief("event_study"), cohort="cohort")


def test_event_study_still_drops_missing_outcomes():
    df = panel(n_units=60, n_periods=8, start=4)
    df.loc[df.index[0], "y"] = np.nan

    result = ca.event_study(df, brief=brief("event_study"), cohort="cohort")

    assert result.n_obs == len(df) - 1


@pytest.mark.parametrize("invalid_outcome", [np.inf, -np.inf])
def test_did_twfe_rejects_infinite_outcomes(invalid_outcome):
    df = panel(n_units=60, n_periods=8, start=4)
    df.loc[df.index[0], "y"] = invalid_outcome

    with pytest.raises(ValueError, match="outcome column 'y' must contain only finite values"):
        ca.did_twfe(df, brief=brief("did"))


@pytest.mark.parametrize("invalid_outcome", [np.inf, -np.inf])
def test_staggered_did_rejects_infinite_outcomes(invalid_outcome):
    df = staggered_panel(n_units=60, n_periods=8)
    df.loc[df.index[0], "y"] = invalid_outcome

    with pytest.raises(ValueError, match="outcome column 'y' must contain only finite values"):
        ca.staggered_did(
            df,
            brief=brief("staggered_did"),
            cohort="cohort",
            control_group="not_yet_treated",
            n_boot=0,
        )


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"leads": 0}, "leads must be a positive integer"),
        ({"leads": 1.5}, "leads must be a positive integer"),
        ({"lags": -1}, "lags must be a nonnegative integer"),
        ({"reference": 2.5}, "reference must be an integer"),
        ({"reference": 5}, "reference must lie within the event-time window"),
        ({"reference": -5}, "reference must lie within the event-time window"),
    ],
)
def test_event_study_rejects_invalid_window_parameters(arguments, message):
    with pytest.raises(ValueError, match=message):
        ca.event_study(
            panel(n_units=60, n_periods=8, start=4),
            brief=brief("event_study"),
            cohort="cohort",
            **arguments,
        )


def test_event_study_requires_observed_treated_reference_period():
    df = panel(n_units=60, n_periods=8, start=4)
    treated_units = df.loc[df["cohort"].notna(), "unit"].unique()
    df = df.loc[~(df["unit"].isin(treated_units) & df["t"].eq(3))]

    with pytest.raises(
        ValueError, match="reference period must include at least one treated observation"
    ):
        ca.event_study(df, brief=brief("event_study"), cohort="cohort")


# --- staggered DiD ------------------------------------------------------------


def staggered_panel(seed=0, n_units=800, n_periods=12):
    rng = np.random.default_rng(seed)
    cohorts = rng.choice([4.0, 6.0, 8.0, np.nan], n_units, p=[0.25, 0.25, 0.25, 0.25])
    rows = []
    alpha = rng.normal(0, 2, n_units)
    lam = rng.normal(0, 1, n_periods).cumsum()
    for i in range(n_units):
        for t in range(n_periods):
            g = cohorts[i]
            treated = not np.isnan(g) and t >= g
            effect = 1.0 + 0.5 * (t - g) if treated else 0.0
            rows.append((i, t, g, alpha[i] + lam[t] + effect + rng.normal(0, 1)))
    return pd.DataFrame(rows, columns=["unit", "t", "cohort", "y"])


def calendar_month_panel():
    """Deterministic staggered panel spanning December 2024 to January 2025."""
    periods = [202411, 202412, 202501, 202502, 202503]
    cohorts = [202501, 202502, np.nan]
    rows = []
    for cohort_index, cohort in enumerate(cohorts):
        for unit_in_cohort in range(4):
            unit = cohort_index * 4 + unit_in_cohort
            unit_effect = unit * 0.25
            for period_index, period in enumerate(periods):
                treated = np.isfinite(cohort) and period >= cohort
                y = unit_effect + 2.0 * period_index + (5.0 if treated else 0.0)
                rows.append((unit, period, cohort, y))
    return pd.DataFrame(rows, columns=["unit", "t", "cohort", "y"])


@pytest.mark.parametrize("control", ["never_treated", "not_yet_treated"])
def test_staggered_did_uses_calendar_months_and_preserves_labels(control):
    df = calendar_month_panel()
    original_periods = set(df["t"])
    r = ca.staggered_did(
        df,
        brief=brief("staggered_did"),
        cohort="cohort",
        period_format="yyyymm",
        control_group=control,
        n_boot=0,
    )

    post = r.group_time[r.group_time["post"]]
    assert not post.empty
    assert post["att"].to_numpy() == pytest.approx(np.full(len(post), 5.0))
    assert r.overall.estimate == pytest.approx(5.0)
    assert set(r.group_time["time"]).issubset(original_periods)
    assert set(r.group_time["cohort"]).issubset({202501.0, 202502.0})
    assert {202501.0, 202502.0}.issubset(set(r.group_time["time"]))

    dynamic = r.dynamic.set_index("event_time")
    assert dynamic.loc[0, "att"] == pytest.approx(5.0)
    assert dynamic.loc[1, "att"] == pytest.approx(5.0)


def test_staggered_did_skips_calendar_post_cells_without_required_previous_month():
    df = calendar_month_panel()
    df = df[df["t"] != 202412].copy()
    r = ca.staggered_did(
        df,
        brief=brief("staggered_did"),
        cohort="cohort",
        period_format="yyyymm",
        control_group="never_treated",
        n_boot=0,
    )

    # November is observed, but January's required December base is absent. It must not
    # be replaced with the more distant November period.
    jan_post = r.group_time[(r.group_time["cohort"] == 202501) & (r.group_time["post"])]
    assert jan_post.empty
    feb_post = r.group_time[(r.group_time["cohort"] == 202502) & (r.group_time["post"])]
    assert not feb_post.empty
    assert feb_post["att"].to_numpy() == pytest.approx(np.full(len(feb_post), 5.0))


@pytest.mark.parametrize(("invalid_column", "invalid_label"), [("t", 202413), ("cohort", 202513)])
def test_staggered_did_rejects_malformed_calendar_month(invalid_column, invalid_label):
    df = calendar_month_panel()
    if invalid_column == "t":
        df.loc[df["t"] == 202412, "t"] = invalid_label
    else:
        df.loc[df["cohort"] == 202501, "cohort"] = invalid_label

    with pytest.raises(ValueError, match="YYYYMM"):
        ca.staggered_did(
            df,
            brief=brief("staggered_did"),
            cohort="cohort",
            period_format="yyyymm",
            control_group="never_treated",
            n_boot=0,
        )


@pytest.mark.parametrize("mixed_column", ["t", "cohort"])
def test_staggered_did_rejects_mixed_calendar_and_numeric_period_labels(mixed_column):
    df = calendar_month_panel()
    if mixed_column == "t":
        df.loc[df["t"] == 202412, "t"] = 2024
    else:
        treated_unit = df["unit"] == 0
        df.loc[treated_unit, "cohort"] = 2024

    with pytest.raises(ValueError, match="YYYYMM"):
        ca.staggered_did(
            df,
            brief=brief("staggered_did"),
            cohort="cohort",
            period_format="yyyymm",
            control_group="never_treated",
            n_boot=0,
        )


def test_numeric_period_coordinates_preserve_infinite_labels():
    assert ca._period_coordinates(np.array([np.inf]), np.array([np.nan]), "numeric") == {
        np.inf: np.inf
    }


@pytest.mark.parametrize("estimator", ["event_study", "staggered_did"])
def test_calendar_estimators_reject_nonfinite_time_labels(estimator):
    df = calendar_month_panel()
    df["t"] = df["t"].astype(float)
    df.loc[df["t"] == 202411, "t"] = np.inf

    with pytest.raises(ValueError, match="time labels must be finite"):
        if estimator == "event_study":
            ca.event_study(
                df,
                brief=brief("event_study"),
                cohort="cohort",
                period_format="yyyymm",
            )
        else:
            ca.staggered_did(
                df,
                brief=brief("staggered_did"),
                cohort="cohort",
                period_format="yyyymm",
                control_group="never_treated",
                n_boot=0,
            )


@pytest.mark.parametrize("estimator", ["event_study", "staggered_did"])
@pytest.mark.parametrize("invalid_time", [np.inf, -np.inf])
def test_numeric_estimators_reject_nonfinite_time_labels(estimator, invalid_time):
    df = panel(n_units=60, n_periods=8, start=4)
    df["t"] = df["t"].astype(float)
    df.loc[df.index[0], "t"] = invalid_time

    with pytest.raises(ValueError, match="time labels must be finite"):
        if estimator == "event_study":
            ca.event_study(df, brief=brief("event_study"), cohort="cohort")
        else:
            ca.staggered_did(
                df,
                brief=brief("staggered_did"),
                cohort="cohort",
                control_group="not_yet_treated",
                n_boot=0,
            )


@pytest.mark.parametrize("estimator", ["event_study", "staggered_did"])
def test_estimators_reject_negative_infinity_cohort(estimator):
    df = panel(n_units=60, n_periods=8, start=4)
    never_treated_unit = df.loc[df["cohort"].isna(), "unit"].iloc[0]
    df.loc[df["unit"] == never_treated_unit, "cohort"] = -np.inf

    with pytest.raises(ValueError, match="cohort labels must not be negative infinity"):
        if estimator == "event_study":
            ca.event_study(df, brief=brief("event_study"), cohort="cohort")
        else:
            ca.staggered_did(
                df,
                brief=brief("staggered_did"),
                cohort="cohort",
                n_boot=0,
            )


def test_calendar_estimators_treat_infinite_cohort_as_never_treated():
    df = calendar_month_panel()
    df["cohort"] = df["cohort"].fillna(np.inf)

    event = ca.event_study(
        df,
        brief=brief("event_study"),
        cohort="cohort",
        period_format="yyyymm",
    )
    did = ca.staggered_did(
        df,
        brief=brief("staggered_did"),
        cohort="cohort",
        period_format="yyyymm",
        control_group="never_treated",
        n_boot=0,
    )

    assert not event.coefficients.empty
    assert did.overall.estimate == pytest.approx(5.0)


def test_event_study_uses_calendar_month_relative_time_without_mutating_labels():
    df = calendar_month_panel()
    original_periods = set(df["t"])
    original_cohorts = set(df["cohort"].dropna())
    es = ca.event_study(
        df,
        brief=brief("event_study"),
        cohort="cohort",
        period_format="yyyymm",
        leads=2,
        lags=2,
    )

    coefficients = es.coefficients.set_index("rel_time")
    assert coefficients.loc[0, "estimate"] == pytest.approx(5.0, abs=1e-10)
    assert coefficients.loc[1, "estimate"] == pytest.approx(5.0, abs=1e-10)
    assert set(df["t"]) == original_periods
    assert set(df["cohort"].dropna()) == original_cohorts
    assert original_periods == {202411, 202412, 202501, 202502, 202503}
    assert original_cohorts == {202501, 202502}


@pytest.mark.parametrize("control", ["never_treated", "not_yet_treated"])
def test_staggered_did_recovers_group_time_effects(control):
    df = staggered_panel()
    r = ca.staggered_did(
        df, brief=brief("staggered_did"), cohort="cohort", control_group=control, n_boot=60
    )
    gt = r.group_time
    post = gt[gt["post"]]
    truth = 1.0 + 0.5 * (post["time"] - post["cohort"])
    assert np.abs(post["att"].to_numpy() - truth.to_numpy()).max() < 0.6
    assert np.abs(post["att"].to_numpy() - truth.to_numpy()).mean() < 0.2
    pre = gt[~gt["post"]]
    assert pre["att"].abs().mean() < 0.2
    expected = float((truth * post["n_cohort"]).sum() / post["n_cohort"].sum())
    assert r.overall.estimate == pytest.approx(expected, abs=0.15)
    assert r.overall.se > 0
    dyn = r.dynamic.set_index("event_time")
    assert dyn.loc[0, "att"] == pytest.approx(1.0, abs=0.25)
    assert dyn.loc[3, "att"] == pytest.approx(2.5, abs=0.3)


def test_staggered_did_requires_controls():
    df = staggered_panel(n_units=60).dropna(subset=["cohort"])
    with pytest.raises(ValueError, match="never-treated"):
        ca.staggered_did(df, brief=brief("staggered_did"), cohort="cohort", n_boot=0)


@pytest.mark.parametrize("n_boot", [-1, 1, 1.5, True])
def test_staggered_did_rejects_invalid_bootstrap_counts(n_boot):
    with pytest.raises(ValueError, match="n_boot must be zero or an integer of at least two"):
        ca.staggered_did(
            staggered_panel(n_units=60),
            brief=brief("staggered_did"),
            cohort="cohort",
            n_boot=n_boot,
        )


@pytest.mark.parametrize("anticipation", [-1, 0.5, True])
def test_staggered_did_rejects_invalid_anticipation_periods(anticipation):
    df = staggered_panel(n_units=60, n_periods=8)

    with pytest.raises(ValueError, match="anticipation must be a nonnegative integer"):
        ca.staggered_did(
            df,
            brief=brief("staggered_did"),
            cohort="cohort",
            anticipation=anticipation,
            n_boot=0,
        )


@pytest.mark.parametrize("method", ["did", "event_study", "staggered_did"])
def test_panel_estimators_reject_duplicate_unit_period_rows(method):
    df = panel(n_units=60, n_periods=8, start=4)
    df = pd.concat([df, df.iloc[[0]]], ignore_index=True)

    with pytest.raises(ValueError, match="one row per unit-period"):
        if method == "did":
            ca.did_twfe(df, brief=brief("did"))
        elif method == "event_study":
            ca.event_study(df, brief=brief("event_study"), cohort="cohort")
        else:
            ca.staggered_did(df, brief=brief("staggered_did"), cohort="cohort", n_boot=0)


def test_staggered_did_rejects_conflicting_cohort_assignments_within_unit():
    df = staggered_panel(n_units=60, n_periods=8)
    treated_unit = df.loc[df["cohort"].notna(), "unit"].iloc[0]
    unit_cohort = df.loc[df["unit"] == treated_unit, "cohort"].iloc[0]
    row_index = df.index[df["unit"] == treated_unit][0]
    df.loc[row_index, "cohort"] = unit_cohort + 1

    with pytest.raises(ValueError, match="one consistent treatment cohort"):
        ca.staggered_did(df, brief=brief("staggered_did"), cohort="cohort", n_boot=0)


@pytest.mark.parametrize("identifier", ["unit", "t"])
@pytest.mark.parametrize("method", ["did", "event_study", "staggered_did"])
def test_panel_estimators_reject_missing_identifiers(identifier, method):
    df = panel(n_units=60, n_periods=8, start=4)
    df.loc[df.index[0], identifier] = np.nan

    with pytest.raises(ValueError, match="unit and time identifiers must not be missing"):
        if method == "did":
            ca.did_twfe(df, brief=brief("did"))
        elif method == "event_study":
            ca.event_study(df, brief=brief("event_study"), cohort="cohort")
        else:
            ca.staggered_did(df, brief=brief("staggered_did"), cohort="cohort", n_boot=0)


def test_event_study_rejects_conflicting_cohort_assignments_within_unit():
    df = panel(n_units=60, n_periods=8, start=4)
    treated_unit = df.loc[df["cohort"].notna(), "unit"].iloc[0]
    unit_cohort = df.loc[df["unit"] == treated_unit, "cohort"].iloc[0]
    row_index = df.index[df["unit"] == treated_unit][0]
    df.loc[row_index, "cohort"] = unit_cohort + 1

    with pytest.raises(ValueError, match="one consistent treatment cohort"):
        ca.event_study(df, brief=brief("event_study"), cohort="cohort")


# --- PSM ----------------------------------------------------------------------


def test_psm_recovers_att_and_balances():
    rng = np.random.default_rng(5)
    n = 4000
    x1, x2 = rng.normal(0, 1, n), rng.normal(0, 1, n)
    p = 1 / (1 + np.exp(-(0.8 * x1 - 0.5 * x2 - 0.3)))
    d = (rng.random(n) < p).astype(float)
    y = 1.5 * d + 2 * x1 + x2 + rng.normal(0, 1, n)
    df = pd.DataFrame({"y": y, "d": d, "x1": x1, "x2": x2})
    naive = y[d == 1].mean() - y[d == 0].mean()
    assert abs(naive - 1.5) > 0.5  # the confounding is real
    r = ca.psm_att(df, brief=brief("psm", covariates=["x1", "x2"]))
    assert r.result.estimate == pytest.approx(1.5, abs=0.3)
    assert r.balanced and r.max_smd_after < 0.1
    before = r.balance.set_index("covariate")["smd_before"]
    assert before["x1"] > 0.3
    assert r.n_matched <= r.n_treated


def test_psm_marks_constant_covariate_with_group_separation_unbalanced():
    df = pd.DataFrame(
        {
            "y": [1.0, 2.0, 1.5, 2.5, 3.0, 4.0, 3.5, 4.5],
            "d": [0, 0, 0, 0, 1, 1, 1, 1],
            "x": [0, 0, 0, 0, 1, 1, 1, 1],
        }
    )

    result = ca.psm_att(df, brief=brief("psm", covariates=["x"]), caliper=None)

    assert math.isinf(result.balance.loc[0, "smd_before"])
    assert math.isinf(result.balance.loc[0, "smd_after"])
    assert not result.balanced

    same_covariate = df.assign(x=0)
    equal_groups = ca.psm_att(
        same_covariate, brief=brief("psm", covariates=["x"]), caliper=None
    )
    assert equal_groups.balance.loc[0, "smd_before"] == 0
    assert equal_groups.balanced


@pytest.mark.parametrize("invalid_outcome", [np.inf, -np.inf])
def test_psm_rejects_infinite_outcomes(invalid_outcome):
    df = pd.DataFrame(
        {
            "y": [1.0, 2.0, 1.5, 2.5, 3.0, 4.0, 3.5, 4.5],
            "d": [0, 0, 0, 0, 1, 1, 1, 1],
            "x": [0.0] * 8,
        }
    )
    df.loc[0, "y"] = invalid_outcome

    with pytest.raises(ValueError, match="outcome column 'y' must contain only finite values"):
        ca.psm_att(df, brief=brief("psm", covariates=["x"]), caliper=None)


def test_psm_still_drops_missing_outcomes():
    df = pd.DataFrame(
        {
            "y": [1.0, 2.0, 1.5, 2.5, 3.0, 4.0, 3.5, 4.5],
            "d": [0, 0, 0, 0, 1, 1, 1, 1],
            "x": [0.0] * 8,
        }
    )
    df.loc[0, "y"] = np.nan

    result = ca.psm_att(df, brief=brief("psm", covariates=["x"]), caliper=None)

    assert result.result.n_obs == len(df) - 1


# --- IV -----------------------------------------------------------------------


def test_iv_recovers_effect_where_ols_is_biased():
    rng = np.random.default_rng(6)
    n = 5000
    z, u = rng.normal(0, 1, n), rng.normal(0, 1, n)
    d = 0.8 * z + u + rng.normal(0, 1, n)
    y = 2.0 * d + 2.0 * u + rng.normal(0, 1, n)
    df = pd.DataFrame({"y": y, "d": d, "z": z})
    ols = np.polyfit(d, y, 1)[0]
    assert ols > 2.4
    r = ca.iv_2sls(df, brief=brief("iv"), instruments=["z"])
    assert r.estimate == pytest.approx(2.0, abs=0.15)
    assert r.details["first_stage_f"] > 100 and not r.details["weak_instrument"]


def test_iv_flags_weak_instrument():
    rng = np.random.default_rng(7)
    n = 500
    z, u = rng.normal(0, 1, n), rng.normal(0, 1, n)
    d = 0.02 * z + u + rng.normal(0, 1, n)
    y = d + u + rng.normal(0, 1, n)
    r = ca.iv_2sls(pd.DataFrame({"y": y, "d": d, "z": z}), brief=brief("iv"), instruments=["z"])
    assert r.details["weak_instrument"]


@pytest.mark.parametrize("invalid_outcome", [np.inf, -np.inf])
def test_iv_rejects_infinite_outcomes(invalid_outcome):
    rng = np.random.default_rng(41)
    df = pd.DataFrame(
        {
            "y": rng.normal(size=100),
            "d": rng.integers(0, 2, size=100),
            "z": rng.normal(size=100),
        }
    )
    df.loc[0, "y"] = invalid_outcome

    with pytest.raises(ValueError, match="outcome column 'y' must contain only finite values"):
        ca.iv_2sls(df, brief=brief("iv"), instruments=["z"])


# --- DML ----------------------------------------------------------------------


@pytest.mark.skipif(not has_module("sklearn"), reason="scikit-learn not installed")
def test_dml_partialling_out_recovers_effect():
    rng = np.random.default_rng(8)
    n = 2000
    x1, x2 = rng.normal(0, 1, n), rng.normal(0, 1, n)
    d = np.sin(x1) + 0.5 * x2**2 + rng.normal(0, 1, n)
    y = 1.0 * d + 2 * np.sin(x1) + x2**2 + rng.normal(0, 1, n)
    df = pd.DataFrame({"y": y, "d": d, "x1": x1, "x2": x2})
    r = ca.dml(
        df,
        brief=brief("dml", covariates=["x1", "x2"]),
        backend="sklearn",
        learner="boosting",
        n_folds=3,
    )
    assert r.estimate == pytest.approx(1.0, abs=0.15)
    assert r.ci[0] < 1.0 < r.ci[1]


@pytest.mark.parametrize("invalid_outcome", [np.inf, -np.inf])
def test_dml_rejects_infinite_outcomes_before_loading_optional_models(invalid_outcome):
    df = pd.DataFrame(
        {
            "y": [1.0, 2.0, 3.0, 4.0],
            "d": [0.0, 1.0, 0.0, 1.0],
            "x": [0.2, 0.4, 0.6, 0.8],
        }
    )
    df.loc[0, "y"] = invalid_outcome

    with pytest.raises(ValueError, match="outcome column 'y' must contain only finite values"):
        ca.dml(df, brief=brief("dml", covariates=["x"]))


# --- sensitivity --------------------------------------------------------------


def test_robustness_value_formula():
    rv = ca.robustness_value(estimate=2.0, se=0.5, dof=400)
    f = 4 / math.sqrt(400)
    assert rv.rv == pytest.approx(0.5 * (math.sqrt(f**4 + 4 * f**2) - f**2))
    assert rv.partial_r2 == pytest.approx(16 / 416)
    assert 0 < rv.rv_alpha < rv.rv
    weak = ca.robustness_value(estimate=0.5, se=0.5, dof=400)
    assert weak.rv_alpha == 0.0
    assert ca.robustness_value(2.0, 0.5, 400, q=0.5).rv < rv.rv
    assert "confounder" in rv.interpretation()
    with pytest.raises(ValueError):
        ca.robustness_value(1.0, 0.0, 100)


@pytest.mark.parametrize("q", [-0.1, 1.1, np.nan, np.inf, -np.inf])
def test_robustness_value_rejects_invalid_q(q):
    with pytest.raises(ValueError, match="q must be finite and between 0 and 1"):
        ca.robustness_value(2.0, 0.5, 400, q=q)


@pytest.mark.parametrize(
    ("estimate", "se", "dof", "q", "alpha"),
    [
        (np.nan, 0.5, 400, 1.0, 0.05),
        (np.inf, 0.5, 400, 1.0, 0.05),
        (2.0, 0.5, np.inf, 1.0, 0.05),
        (2.0, 0.5, 400, 1.0, np.nan),
        (2.0, 0.5, 400, 1.0, 0.0),
        (2.0, 0.5, 400, 1.0, 1.0),
    ],
)
def test_robustness_value_rejects_nonfinite_or_out_of_range_inputs(estimate, se, dof, q, alpha):
    with pytest.raises(ValueError):
        ca.robustness_value(estimate, se, dof, q=q, alpha=alpha)


def test_e_values():
    assert ca.e_value(3.9)["e_value"] == pytest.approx(3.9 + math.sqrt(3.9 * 2.9))
    assert ca.e_value(0.5)["e_value"] == pytest.approx(2 + math.sqrt(2))
    assert ca.e_value(1.5, ci_limit=0.9)["e_value_ci"] == 1.0
    assert ca.e_value(2.0, ci_limit=1.4)["e_value_ci"] == pytest.approx(1.4 + math.sqrt(1.4 * 0.4))
    assert ca.e_value_from_smd(0.5, se=0.1)["e_value"] > 1


@pytest.mark.parametrize("rr", [np.nan, np.inf, -np.inf, 0.0, -1.0])
def test_e_value_rejects_invalid_risk_ratios(rr):
    with pytest.raises(ValueError, match="risk ratios must be finite and positive"):
        ca.e_value(rr)


@pytest.mark.parametrize("ci_limit", [np.nan, np.inf, -np.inf, 0.0, -1.0])
def test_e_value_rejects_invalid_confidence_limits(ci_limit):
    with pytest.raises(ValueError, match="confidence limits must be finite and positive"):
        ca.e_value(2.0, ci_limit=ci_limit)


@pytest.mark.parametrize("d", [np.nan, np.inf, -np.inf])
def test_e_value_from_smd_rejects_nonfinite_effect_sizes(d):
    with pytest.raises(ValueError, match="standardized mean difference must be finite"):
        ca.e_value_from_smd(d)


@pytest.mark.parametrize("se", [np.nan, np.inf, -np.inf, 0.0, -0.1])
def test_e_value_from_smd_rejects_invalid_standard_errors(se):
    with pytest.raises(ValueError, match="standard error must be finite and positive"):
        ca.e_value_from_smd(0.5, se=se)


def _rv_alpha_by_search(estimate, se, dof, q=1.0, alpha=0.05):
    """RV_{q,alpha} straight from its definition: the smallest r such that some confounder
    with partial R^2 <= r with both treatment and outcome makes the adjusted estimate
    insignificant. With r_d = r the best r_y is min(r, r / (r + f*^2)) (Cauchy-Schwarz)."""
    from spa.analytics.stats import t_critical

    fq = q * abs(estimate / se) / math.sqrt(dof)
    fs = t_critical(1 - alpha, dof - 1) / math.sqrt(dof - 1)

    def kills(r):
        ry = min(r, r / (r + fs**2))
        return fq * math.sqrt(1 - r) <= math.sqrt(ry * r) + fs * math.sqrt(1 - ry)

    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if kills(mid) else (mid, hi)
    return hi


@pytest.mark.skipif(not has_module("scipy"), reason="hand values use Student-t critical values")
def test_robustness_value_matches_cinelli_hazlett_by_hand():
    # t = 4, dof = 400: f = 0.2, f* = t*_{.975,399} / sqrt(399) = 0.0984195; f_q - f* = 0.101581
    # RV_alpha = (sqrt(0.101581^4 + 4 * 0.101581^2) - 0.101581^2) / 2 = 0.0965522
    regular = ca.robustness_value(2.0, 0.5, 400)
    assert regular.rv_alpha == pytest.approx(0.0965522, abs=1e-6)
    # t = 60, dof = 100: f_q = 6 > 1 / f* = 5.0145, the extreme scenario:
    # RV_alpha = (36 - 0.1994213^2) / (1 + 36) = 0.9718981 (the regular formula would say 0.97192)
    extreme = ca.robustness_value(60.0, 1.0, 100)
    assert extreme.rv_alpha == pytest.approx(0.9718981, abs=1e-6)
    for args in [(2.0, 0.5, 400), (60.0, 1.0, 100), (9.0, 1.0, 30), (3.0, 1.0, 50, 0.5)]:
        assert ca.robustness_value(*args).rv_alpha == pytest.approx(
            _rv_alpha_by_search(*args), abs=1e-9
        ), args


def test_missing_standard_error_is_never_significant():
    df = staggered_panel(n_units=120)
    no_boot = ca.staggered_did(df, brief=brief("staggered_did"), cohort="cohort", n_boot=0)
    assert math.isnan(no_boot.overall.se) and math.isnan(no_boot.overall.p_value)
    assert not no_boot.overall.significant  # was True: se=0 gave the interval (att, att)

    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, 50)
    d = np.zeros(50)
    d[0] = 1.0
    one = pd.DataFrame({"y": x + 5 * d, "d": d, "x1": x})
    r = ca.psm_att(one, brief=brief("psm", covariates=["x1"]), caliper=None)
    assert r.n_matched == 1
    assert math.isnan(r.result.se) and not r.result.significant
