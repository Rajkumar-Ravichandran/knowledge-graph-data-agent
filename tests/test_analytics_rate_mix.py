"""Rate/mix decomposition: exact additivity, pure-rate and pure-mix cases, shares."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from spa.analytics.rate_mix import contribution_shares, decompose, decompose_frames, decompose_rows


def _frame(rows):
    return pd.DataFrame(rows, columns=["slice", "numerator", "denominator"])


@pytest.mark.parametrize("method", ["midpoint", "base"])
def test_random_inputs_are_exactly_additive(method):
    rng = np.random.default_rng(3)
    for _ in range(50):
        k = rng.integers(2, 8)
        den0, den1 = rng.integers(1, 1000, k), rng.integers(1, 1000, k)
        b = _frame([(f"s{i}", rng.integers(0, d + 1), d) for i, d in enumerate(den0)])
        c = _frame([(f"s{i}", rng.integers(0, d + 1), d) for i, d in enumerate(den1)])
        r = decompose_frames(b, c, method=method)
        assert r.rate_effect + r.mix_effect == pytest.approx(r.change, abs=1e-12)
        assert r.slices["total_effect"].sum() == pytest.approx(r.change, abs=1e-12)
        assert abs(r.residual) < 1e-12


def test_pure_mix_shift_has_zero_rate_effect():
    b = _frame([("phone", 50, 100), ("chat", 80, 100)])
    c = _frame([("phone", 25, 50), ("chat", 120, 150)])  # same slice rates, more chat
    r = decompose_frames(b, c)
    assert r.rate_effect == pytest.approx(0.0, abs=1e-12)
    assert r.mix_effect == pytest.approx(r.change)
    assert r.dominant_driver == "mix"
    assert r.change > 0


def test_pure_rate_change_has_zero_mix_effect():
    b = _frame([("a", 50, 100), ("b", 30, 100)])
    c = _frame([("a", 60, 100), ("b", 30, 100)])
    r = decompose_frames(b, c)
    assert r.mix_effect == pytest.approx(0.0, abs=1e-12)
    assert r.rate_effect == pytest.approx(0.05)
    assert r.rate_share == pytest.approx(1.0)
    top = r.top_contributors(1)
    assert top.loc[0, "slice"] == "a"


def test_new_and_disappearing_slices_keep_identity():
    b = _frame([("a", 50, 100), ("gone", 10, 50)])
    c = _frame([("a", 55, 100), ("new", 40, 50)])
    r = decompose_frames(b, c)
    assert r.rate_effect + r.mix_effect == pytest.approx(r.change, abs=1e-12)
    new = r.slices.set_index("slice").loc["new"]
    assert new["rate_effect"] == pytest.approx(0.0)


def test_shares_sum_to_one():
    b = _frame([("a", 50, 100), ("b", 30, 100), ("c", 10, 40)])
    c = _frame([("a", 40, 120), ("b", 45, 90), ("c", 5, 40)])
    s = contribution_shares(decompose_frames(b, c))
    assert s["signed_share"].sum() == pytest.approx(1.0)
    assert s["abs_share"].sum() == pytest.approx(1.0)
    assert (s["abs_share"].diff().dropna() <= 1e-12).all()


def test_long_and_row_level_interfaces_agree():
    rng = np.random.default_rng(1)
    n = 4000
    rows = pd.DataFrame(
        {
            "week": rng.choice(["w1", "w2"], n),
            "channel": rng.choice(["phone", "chat", "email"], n),
        }
    )
    rows["fcr"] = rng.random(n) < np.where(rows["channel"] == "chat", 0.8, 0.6)
    r_rows = decompose_rows(rows, "channel", "fcr", "week", "w1", "w2")
    agg = rows.groupby(["week", "channel"]).agg(num=("fcr", "sum"), den=("fcr", "size"))
    r_long = decompose(agg.reset_index(), "channel", "num", "den", "week", "w1", "w2")
    assert r_rows.change == pytest.approx(r_long.change)
    assert r_rows.rate_effect == pytest.approx(r_long.rate_effect)


def test_zero_denominator_period_rejected():
    with pytest.raises(ValueError):
        decompose_frames(_frame([("a", 0, 0)]), _frame([("a", 1, 2)]))
    with pytest.raises(ValueError):
        decompose_frames(_frame([("a", 1, 2)]), _frame([("a", 1, 2)]), method="nope")


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("numerator", np.nan, "present and finite"),
        ("denominator", np.nan, "present and finite"),
        ("numerator", np.inf, "present and finite"),
        ("denominator", -np.inf, "present and finite"),
        ("denominator", -1, "non-negative"),
    ],
)
def test_invalid_count_rows_are_rejected_even_when_the_slice_sum_looks_valid(
    column, value, message
):
    base = _frame([("a", 10, 10), ("a", 5, 5)])
    base[["numerator", "denominator"]] = base[["numerator", "denominator"]].astype(float)
    base.loc[0, column] = value
    comparison = _frame([("a", 12, 20)])

    with pytest.raises(ValueError, match=message):
        decompose_frames(base, comparison)


def test_missing_numerator_is_not_silently_counted_as_zero():
    base = _frame([("a", np.nan, 100)])
    comparison = _frame([("a", 50, 100)])

    with pytest.raises(ValueError, match="present and finite"):
        decompose_frames(base, comparison)


def test_nonzero_numerator_with_zero_denominator_is_rejected():
    base = _frame([("a", 10, 0), ("a", 5, 10)])
    comparison = _frame([("a", 12, 20)])

    with pytest.raises(ValueError, match="denominators are zero"):
        decompose_frames(base, comparison)
