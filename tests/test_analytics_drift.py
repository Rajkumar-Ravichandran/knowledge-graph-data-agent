import gzip
import json

import numpy as np
import pandas as pd
import pytest

from spa.analytics import MissingDependency, drift
from spa.analytics.drift import DriftCheck, _adjust_bh, _finish_grading, compare_cohorts
from spa.cli import main


def _check(report, name):
    return next(check for check in report.checks if check.check == name)


def test_stable_cohorts_pass_and_planted_shifts_fail():
    pytest.importorskip("scipy")
    reference = pd.DataFrame(
        {
            "amount": np.arange(100, dtype=float),
            "channel": ["chat", "phone"] * 50,
        }
    )
    stable = reference.copy()
    report = compare_cohorts(reference, stable, ["amount", "channel"], min_effect=0.1)
    assert report.status == "pass"

    shifted = pd.DataFrame(
        {
            "amount": np.arange(100, dtype=float) + 500,
            "channel": ["email", "email"] * 50,
        }
    )
    report = compare_cohorts(reference, shifted, ["amount", "channel"], min_effect=0.1)
    assert report.status == "fail"
    assert _check(report, "distribution:amount").status == "fail"
    assert _check(report, "distribution:channel").status == "fail"


def test_missingness_is_checked_separately_and_adjusted():
    pytest.importorskip("scipy")
    reference = pd.DataFrame({"value": [1.0] * 200})
    current = pd.DataFrame({"value": [None] * 100 + [1.0] * 100})
    report = compare_cohorts(reference, current, ["value"], min_effect=0.1)
    missingness = _check(report, "missingness:value")
    assert missingness.status == "fail"
    assert missingness.effect_size == 0.5
    assert missingness.q_value is not None and missingness.q_value < 0.05


def test_sparse_categories_and_small_samples_warn():
    pytest.importorskip("scipy")
    reference = pd.DataFrame({"category": ["common"] * 39 + ["rare"]})
    current = pd.DataFrame({"category": ["common"] * 40})
    report = compare_cohorts(reference, current, ["category"], min_samples=20)
    category = _check(report, "distribution:category")
    assert category.status == "warn"
    assert category.p_value is None
    assert "sparse" in category.detail

    small = compare_cohorts(reference.iloc[:10], current.iloc[:10], ["category"])
    assert small.status == "warn"
    assert _check(small, "distribution:category").method == "insufficient sample"


def test_dtype_change_and_input_validation_are_explicit():
    pytest.importorskip("scipy")
    reference = pd.DataFrame({"value": np.arange(40)})
    current = pd.DataFrame({"value": [str(value) for value in range(40)]})
    report = compare_cohorts(reference, current, ["value"])
    assert _check(report, "distribution:value").method == "dtype change"
    assert _check(report, "distribution:value").status == "fail"

    for columns in ("value", [], [""]):
        try:
            compare_cohorts(reference, reference, columns)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid columns accepted: {columns!r}")


def test_benjamini_hochberg_q_values_are_monotone():
    checks = [DriftCheck(str(p), "pass", "test", 1, 1, 0, p, None, "") for p in (0.01, 0.04, 0.03)]
    _adjust_bh(checks)
    assert [check.q_value for check in checks] == [0.03, 0.04, 0.04]


def test_grading_preserves_explicit_dtype_failure():
    check = DriftCheck("distribution:value", "fail", "dtype change", 40, 40, 1.0, None, None, "")
    _finish_grading([check], alpha=0.05, min_effect=0.1)
    assert check.status == "fail"


def test_drift_cli_prints_json_and_fails_on_material_shift(tmp_path, capsys):
    pytest.importorskip("scipy")
    reference = tmp_path / "reference.csv"
    current = tmp_path / "current.csv"
    pd.DataFrame({"value": np.arange(80)}).to_csv(reference, index=False)
    pd.DataFrame({"value": np.arange(80) + 100}).to_csv(current, index=False)

    result = main(
        [
            "quality",
            "drift",
            "--reference",
            str(reference),
            "--current",
            str(current),
            "--columns",
            "value",
            "--json",
        ]
    )
    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["status"] == "fail"
    assert any(check["check"] == "distribution:value" for check in output["checks"])


@pytest.mark.parametrize("duplicate_cohort", ["reference", "current"])
@pytest.mark.parametrize(("suffix", "leading_blank_lines"), [(".csv", ""), (".csv.gz", "\n\n")])
def test_drift_cli_rejects_duplicate_csv_headers_in_either_cohort(
    tmp_path, capsys, duplicate_cohort, suffix, leading_blank_lines
):
    reference = tmp_path / f"reference{suffix}"
    current = tmp_path / f"current{suffix}"
    duplicate_csv = leading_blank_lines + "value,value\n" + "1,0\n" * 40
    unique_csv = leading_blank_lines + "value,other\n" + "1,0\n" * 40

    def write_csv(path, contents):
        if suffix.endswith(".gz"):
            with gzip.open(path, "wt", encoding="utf-8", newline="") as stream:
                stream.write(contents)
        else:
            path.write_text(contents, encoding="utf-8")

    write_csv(reference, duplicate_csv if duplicate_cohort == "reference" else unique_csv)
    write_csv(current, duplicate_csv if duplicate_cohort == "current" else unique_csv)

    result = main(
        [
            "quality",
            "drift",
            "--reference",
            str(reference),
            "--current",
            str(current),
            "--columns",
            "value",
            "--json",
        ]
    )

    captured = capsys.readouterr()
    assert result == 1
    assert captured.out == ""
    assert "duplicate column names" in captured.err


@pytest.mark.parametrize("non_finite", [np.inf, -np.inf])
def test_drift_cli_fails_when_numeric_cohort_contains_infinity(
    tmp_path, capsys, monkeypatch, non_finite
):
    from types import SimpleNamespace

    monkeypatch.setattr(
        drift,
        "optional_import",
        lambda *args, **kwargs: SimpleNamespace(
            ks_2samp=lambda *args, **kwargs: SimpleNamespace(statistic=0.0, pvalue=1.0)
        ),
    )
    reference = tmp_path / "reference.csv"
    current = tmp_path / "current.csv"
    pd.DataFrame({"value": np.ones(40)}).to_csv(reference, index=False)
    pd.DataFrame({"value": [1.0] * 39 + [non_finite]}).to_csv(current, index=False)

    result = main(
        [
            "quality",
            "drift",
            "--reference",
            str(reference),
            "--current",
            str(current),
            "--columns",
            "value",
            "--json",
        ]
    )

    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["status"] == "fail"
    invalid = next(check for check in output["checks"] if check["check"] == "finite-values:value")
    assert invalid["status"] == "fail"
    assert "0 reference and 1 current" in invalid["detail"]


def test_drift_cli_reports_missing_optional_dependency(tmp_path, capsys, monkeypatch):
    reference = tmp_path / "reference.csv"
    current = tmp_path / "current.csv"
    pd.DataFrame({"value": [1, 2]}).to_csv(reference, index=False)
    pd.DataFrame({"value": [1, 2]}).to_csv(current, index=False)

    def unavailable(*args, **kwargs):
        raise MissingDependency("install the stats extra")

    monkeypatch.setattr(drift, "optional_import", unavailable)
    result = main(
        [
            "quality",
            "drift",
            "--reference",
            str(reference),
            "--current",
            str(current),
            "--columns",
            "value",
        ]
    )
    assert result == 1
    assert "install the stats extra" in capsys.readouterr().err
