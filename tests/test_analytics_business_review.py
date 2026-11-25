"""Weekly business review: ITT math, bands, targets parsing, transfer-rate arithmetic."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from spa.analytics import business_review as br
from spa.data.generate import write_warehouse


def test_itt_orientation():
    assert br.compute_itt(0.80, 0.78, "higher_better") == pytest.approx(102.564, abs=1e-3)
    assert br.compute_itt(0.12, 0.10, "lower_better") == pytest.approx(83.333, abs=1e-3)
    assert br.compute_itt(0.10, 0.12, "lower_better") == pytest.approx(120.0)
    assert br.compute_itt(5, 5, "neutral") is None
    assert br.compute_itt(None, 1, "higher_better") is None
    assert br.compute_itt(float("nan"), 1, "higher_better") is None
    assert br.compute_itt(1, 0, "higher_better") == pytest.approx(101.0)  # difference form
    assert br.compute_itt(0, 1, "lower_better") is None  # ratio would divide by zero
    with pytest.raises(ValueError):
        br.compute_itt(1, 1, "up")


@pytest.mark.parametrize(
    ("actual", "target", "direction", "unit", "itt", "band"),
    [
        # Documented example: NPS -10.5 against -8 is a miss (ratio would give 131, green).
        (-10.5, -8, "higher_better", "score", 97.5, "at_risk"),
        (-6.0, -8, "higher_better", "score", 102.0, "on_track"),
        (-20.0, -8, "higher_better", "score", 88.0, "off_track"),
        # Negative target without a declared unit still avoids the ratio.
        (-10.5, -8, "higher_better", None, 97.5, "at_risk"),
        # Lower-is-better metric with a negative target: being lower is the hit.
        (-10.0, -8, "lower_better", None, 102.0, "on_track"),
        (-5.0, -8, "lower_better", None, 97.0, "at_risk"),
        # Zero target: difference form, both directions.
        (2.0, 0, "higher_better", None, 102.0, "on_track"),
        (2.0, 0, "lower_better", None, 98.0, "at_risk"),
        # Zero target on a rate scale is measured in percentage points.
        (0.03, 0.0, "lower_better", "rate", 97.0, "at_risk"),
        # Score metric with a positive target still uses points, not a ratio.
        (12.0, 10.0, "higher_better", "score", 102.0, "on_track"),
    ],
)
def test_itt_difference_form(actual, target, direction, unit, itt, band):
    value = br.compute_itt(actual, target, direction, unit=unit)
    assert value == pytest.approx(itt)
    assert br.itt_method(target, direction, unit) == "difference"
    assert br.itt_band(value).name == band


def test_itt_ratio_form_and_pins():
    # Documented examples from the itt-method node.
    assert br.compute_itt(0.706, 0.72, "higher_better", unit="rate") == pytest.approx(
        98.06, abs=0.01
    )
    assert br.compute_itt(8.46, 8.6, "lower_better", unit="minutes") == pytest.approx(
        101.65, abs=0.01
    )
    assert br.itt_band(br.compute_itt(0.182, 0.17, "lower_better", unit="rate")).name == "off_track"
    assert br.itt_method(0.72, "higher_better", "rate") == "ratio"
    # A pinned formula wins, but a ratio is never applied to a non-positive target.
    assert br.compute_itt(-10.5, -8, "higher_better", formula="ratio") == pytest.approx(97.5)
    assert br.compute_itt(
        0.75, 0.72, "higher_better", formula="difference", unit="rate"
    ) == pytest.approx(103.0)
    assert br.compute_itt(5, 5, "higher_better", formula="none") is None
    assert br.itt_method(5, "neutral") is None
    with pytest.raises(ValueError):
        br.itt_method(5, "higher_better", formula="weird")


def test_classify_formula_text():
    assert br.classify_formula("100 x actual / target") == "ratio"
    assert br.classify_formula("100 x target / actual") == "ratio"
    assert br.classify_formula("100 + (actual - target)") == "difference"
    assert br.classify_formula("none; variance to plan in %") == "none"
    assert br.classify_formula("ask finance") is None


def test_relative_change_and_plan_variance_signs():
    assert br.relative_change(-10.5, -8) == pytest.approx(-0.3125)  # got worse -> negative
    assert br.relative_change(-6, -8) == pytest.approx(0.25)
    assert br.relative_change(5, 0) is None
    assert br.variance_to_plan(77310, 78000) == pytest.approx(-0.00885, abs=1e-5)
    assert br.variance_to_plan(1, 0) is None


def test_review_scores_negative_nps_as_a_miss():
    table = br.build_business_review(
        actuals={"nps": -10.5, "contact_volume": 90000.0, "aht_minutes": 8.46},
        priors={"nps": -8.0, "contact_volume": 78000.0, "aht_minutes": 8.7},
        targets={"nps": -8.0, "contact_volume": 78000.0, "aht_minutes": 8.6},
        directions={
            "nps": "higher_better",
            "contact_volume": "neutral",
            "aht_minutes": "lower_better",
        },
        units={"nps": "score", "contact_volume": "count", "aht_minutes": "minutes"},
    ).set_index("metric")
    nps = table.loc["nps"]
    assert nps["itt"] == pytest.approx(97.5) and nps["band"] == "at_risk"
    assert nps["itt_method"] == "difference"
    assert nps["change_pct"] < 0 and nps["change_verdict"] == "worse"
    aht = table.loc["aht_minutes"]
    assert aht["itt_method"] == "ratio" and aht["band"] == "on_track"
    vol = table.loc["contact_volume"]
    assert pd.isna(vol["itt"]) and vol["plan_status"] == "off_plan"
    assert vol["variance_to_plan"] == pytest.approx(12000 / 78000)
    assert "to plan" in br.review_to_markdown(table.reset_index())


def test_change_relative_sign_for_negative_means():
    from spa.analytics.stats import mean_change

    r = mean_change(-8.0, 30.0, 500, -10.5, 30.0, 500)
    assert r.relative_change == pytest.approx(-0.3125)


def test_live_targets_file_scores_fy2025_orientation_table():
    path = br.default_targets_path()
    if not path.exists():
        pytest.skip("knowledge_graph/TARGETS.md not present")
    t = br.load_targets(path)
    units = br.load_units()
    if t.formulas:
        assert t.formula("nps") == "difference"
        assert t.formula("fcr_rate") == "ratio"
        assert t.formula("contact_volume") == "none"
    nps = br.compute_itt(
        -10.5, -8, "higher_better", unit=units.get("nps"), formula=t.formula("nps")
    )
    assert nps == pytest.approx(97.5)
    assert br.itt_band(nps, t.bands).color in ("amber", "")


@pytest.mark.parametrize(
    ("itt", "band"),
    [
        (130, "on_track"),
        (100, "on_track"),
        (99.99, "at_risk"),
        (95, "at_risk"),
        (94.9, "off_track"),
        (0, "off_track"),
        (None, None),
    ],
)
def test_default_bands(itt, band):
    b = br.itt_band(itt)
    assert (b.name if b else None) == band


TARGETS_MD = """
# Targets

## Monthly

| Metric | Period | Target |
|---|---|---|
| fcr_rate | 2025-06 | 78% |
| fcr_rate | 2025-07 | 0.80 |
| transfer_rate | annual | 12% |

## Wide

| Metric | Jan | Feb |
|---|---|---|
| aht_minutes | 8.5 | 8.2 |

## ITT bands

| Band | Minimum ITT | Color |
|---|---|---|
| on_track | 100 | green |
| watch | 97 | amber |
| off_track | below 97 | red |
"""


def test_parse_targets_long_wide_and_bands(tmp_path):
    t = br.parse_targets(TARGETS_MD, year=2025)
    assert t.get("fcr_rate", "2025-06") == pytest.approx(0.78)
    assert t.get("fcr_rate", "2025-07-13") == pytest.approx(0.80)
    assert t.get("fcr_rate", "2025-08") is None
    assert t.get("transfer_rate", "2025-06") == pytest.approx(0.12)
    assert t.get("aht_minutes", "2025-02") == pytest.approx(8.2)
    assert [b.name for b in t.bands] == ["on_track", "watch", "off_track"]
    assert br.itt_band(98, t.bands).name == "watch"
    assert br.itt_band(96, t.bands).name == "off_track"
    p = tmp_path / "TARGETS.md"
    p.write_text(TARGETS_MD)
    loaded = br.load_targets(p, year=2025)
    assert loaded.source == p and loaded.get("fcr_rate", "2025-06") == pytest.approx(0.78)


def test_missing_targets_file_is_tolerated(tmp_path):
    t = br.load_targets(tmp_path / "nope.md")
    assert t.values == {} and t.source is None and t.bands == br.DEFAULT_BANDS


def test_transfer_rate_math():
    assert br.transfer_rate(30, 200) == pytest.approx(0.15)
    assert math.isnan(br.transfer_rate(0, 0))
    with pytest.raises(ValueError):
        br.transfer_rate(5, 4)
    weekly = pd.DataFrame(
        {
            "week_start": pd.to_datetime(
                ["2025-06-01", "2025-06-08", "2025-06-15", "2025-06-22", "2025-06-29", "2025-07-06"]
            ),
            "target": [0.14, 0.14, 0.13, 0.13, 0.12, 0.12],
            "transferred": [10, 30, 10, 10, 50, 12],
            "contacts": [100, 100, 100, 100, 400, 100],
        }
    )
    # Week of 06-29 starts in June, so it belongs to June even though it ends in July.
    targets = br.monthly_targets_from_weekly(weekly)
    assert targets["2025-06"] == pytest.approx((0.14 + 0.14 + 0.13 + 0.13 + 0.12) / 5)
    assert targets["2025-07"] == pytest.approx(0.12)
    actual = br.monthly_rate_from_weekly(weekly, "transferred", "contacts")
    assert actual["2025-06"] == pytest.approx(110 / 800)  # pooled, not a mean of weekly rates
    assert actual["2025-06"] != pytest.approx((0.1 + 0.3 + 0.1 + 0.1 + 0.125) / 5)


def test_build_business_review_rows():
    table = br.build_business_review(
        actuals={"fcr_rate": 0.76, "transfer_rate": 0.11, "contact_volume": 1500.0},
        priors={"fcr_rate": 0.80, "transfer_rate": 0.12, "contact_volume": 1400.0},
        targets={"fcr_rate": 0.78, "transfer_rate": 0.12},
        directions={
            "fcr_rate": "higher_better",
            "transfer_rate": "lower_better",
            "contact_volume": "neutral",
        },
        counts={"fcr_rate": (1600, 2000, 1520, 2000)},
    ).set_index("metric")
    assert table.loc["fcr_rate", "band"] == "at_risk"
    assert table.loc["fcr_rate", "change_verdict"] == "worsened"
    assert table.loc["transfer_rate", "band"] == "on_track"
    assert table.loc["transfer_rate", "change_verdict"] == "better"
    assert pd.isna(table.loc["contact_volume", "itt"])
    assert table.loc["contact_volume", "change_verdict"] == "up"
    md = br.review_to_markdown(table.reset_index())
    assert md.startswith("| Metric |") and "fcr_rate" in md


def test_demo_weekly_review(tmp_path):
    db = tmp_path / "acme.duckdb"
    write_warehouse(db)
    targets = br.parse_targets(
        "| metric | target |\n|---|---|\n| fcr_rate | 0.70 |\n| transfer_rate | 0.20 |\n"
    )
    table, start = br.demo_weekly_review(db, "2025-08-15", targets=targets)
    assert start.isoformat() == "2025-08-03"  # Sunday: operating-calendar weeks
    t = table.set_index("metric")
    assert set(t.index) == {
        "contact_volume",
        "fcr_rate",
        "transfer_rate",
        "aht_minutes",
        "csat_rate",
        "nps",
    }
    assert 0.5 < t.loc["fcr_rate", "actual"] < 0.9
    assert t.loc["fcr_rate", "band"] is not None
    directions = br.load_directions()
    if directions:  # the live KG declares metric directions
        assert directions.get("transfer_rate") == "lower_better"


def test_weekly_volume_is_compared_with_a_weekly_share_of_the_monthly_plan(tmp_path):
    targets = br.parse_targets(
        "| metric | 2025-07 | 2025-08 |\n|---|---|---|\n| contact_volume | 3100 | 6200 |\n"
    )
    # A week inside August: 7 days of 6200 / 31.
    assert br.count_target_for_window(targets, "contact_volume", "2025-08-04", "2025-08-10") == (
        pytest.approx(1400.0)
    )
    # Spanning July/August: 3 July days at 100 a day + 4 August days at 200 a day.
    assert br.count_target_for_window(targets, "contact_volume", "2025-07-29", "2025-08-04") == (
        pytest.approx(1100.0)
    )
    assert br.count_target_for_window(targets, "contact_volume", "2025-09-01", "2025-09-07") is None

    db = tmp_path / "acme.duckdb"
    write_warehouse(db)
    table, start = br.demo_weekly_review(db, "2025-08-15", targets=targets)
    row = table.set_index("metric").loc["contact_volume"]
    assert row["target"] == pytest.approx(1400.0)  # was 6200: a month's plan for one week
    assert abs(row["variance_to_plan"]) < 0.5
