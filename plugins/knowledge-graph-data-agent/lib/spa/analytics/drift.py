"""Offline reference/current cohort drift checks with effect sizes and FDR control."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from math import sqrt
from typing import Any, Literal

import numpy as np
import pandas as pd

from spa.analytics import optional_import
from spa.analytics.stats import two_proportion_z

Status = Literal["pass", "warn", "fail"]


@dataclass
class DriftCheck:
    """One distribution or missingness comparison for a selected column."""

    check: str
    status: Status
    method: str
    reference_n: int
    current_n: int
    effect_size: float | None
    p_value: float | None
    q_value: float | None
    detail: str


@dataclass
class DriftReport:
    """Feature-level drift checks and the thresholds used to grade them."""

    checks: list[DriftCheck]
    alpha: float
    min_samples: int
    min_effect: float

    @property
    def status(self) -> Status:
        if any(check.status == "fail" for check in self.checks):
            return "fail"
        if any(check.status == "warn" for check in self.checks):
            return "warn"
        return "pass"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "alpha": self.alpha,
            "min_samples": self.min_samples,
            "min_effect": self.min_effect,
            "checks": [asdict(check) for check in self.checks],
        }

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(check) for check in self.checks])

    def to_markdown(self) -> str:
        lines = [
            f"Drift report: **{self.status.upper()}** "
            f"(BH-adjusted alpha={self.alpha:g}, minimum effect={self.min_effect:g})",
            "",
            "| Check | Status | Method | Effect | p-value | q-value | Detail |",
            "|---|---|---|---:|---:|---:|---|",
        ]
        for check in self.checks:
            effect = "—" if check.effect_size is None else f"{check.effect_size:.4f}"
            p_value = "—" if check.p_value is None else f"{check.p_value:.4g}"
            q_value = "—" if check.q_value is None else f"{check.q_value:.4g}"
            lines.append(
                f"| {check.check} | {check.status} | {check.method} | "
                f"{effect} | {p_value} | {q_value} | {check.detail} |"
            )
        return "\n".join(lines)


def _adjust_bh(checks: list[DriftCheck]) -> None:
    """Set monotone Benjamini–Hochberg q-values for all checks with p-values."""
    indexed = [(i, check.p_value) for i, check in enumerate(checks) if check.p_value is not None]
    for index, p_value in indexed:
        if not np.isfinite(p_value) or not 0 <= p_value <= 1:
            raise ValueError(
                f"statistical test returned an invalid p-value for {checks[index].check}"
            )
    ranked = sorted(indexed, key=lambda item: item[1])
    n = len(ranked)
    running = 1.0
    for rank_index in range(n - 1, -1, -1):
        check_index, p_value = ranked[rank_index]
        rank = rank_index + 1
        running = min(running, float(p_value) * n / rank)
        checks[check_index].q_value = min(1.0, running)


def _grade(
    check: str,
    method: str,
    reference_n: int,
    current_n: int,
    effect_size: float | None,
    p_value: float | None,
    detail: str,
) -> DriftCheck:
    return DriftCheck(
        check,
        "warn" if p_value is None or effect_size is None else "pass",
        method,
        reference_n,
        current_n,
        effect_size,
        p_value,
        None,
        detail,
    )


def _finish_grading(checks: list[DriftCheck], alpha: float, min_effect: float) -> None:
    _adjust_bh(checks)
    for check in checks:
        if check.status == "fail":
            # Preserve explicit contract failures such as a reference/current dtype change.
            continue
        if check.p_value is None or check.effect_size is None:
            check.status = "warn"
            continue
        significant = check.q_value is not None and check.q_value < alpha
        material = check.effect_size >= min_effect
        if significant and material:
            check.status = "fail"
        elif significant or material:
            check.status = "warn"
        else:
            check.status = "pass"


def compare_cohorts(
    reference: pd.DataFrame,
    current: pd.DataFrame,
    columns: Sequence[str],
    *,
    alpha: float = 0.05,
    min_samples: int = 30,
    min_effect: float = 0.1,
) -> DriftReport:
    """Compare explicitly selected columns in two cohorts without modifying either frame.

    Numeric distributions use a two-sided Kolmogorov–Smirnov test (D as effect size); infinite
    numeric values are reported as invalid inputs instead of being silently dropped. Categorical
    distributions use chi-square (Cramér's V as effect size) only when every expected cell count
    is at least five; sparse tables return a warning with descriptive Cramér's V and no p-value.
    Missing-rate changes are tested separately with a two-proportion z-test. Valid p-values are
    adjusted together with Benjamini–Hochberg before status is assigned.

    ``min_effect`` is a practical-effect threshold, not a universal domain boundary. Calibrate it
    against historical data before using ``fail`` as an automated production gate.
    """
    if not isinstance(reference, pd.DataFrame) or not isinstance(current, pd.DataFrame):
        raise TypeError("reference and current must be pandas DataFrames")
    if isinstance(columns, str) or len(columns) == 0:
        raise ValueError("columns must be a non-empty sequence of column names")
    if any(not isinstance(column, str) or not column for column in columns):
        raise ValueError("column names must be non-empty strings")
    if len(set(columns)) != len(columns):
        raise ValueError("columns must not contain duplicates")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    if not isinstance(min_samples, int) or isinstance(min_samples, bool) or min_samples < 2:
        raise ValueError("min_samples must be at least 2")
    if not 0 <= min_effect <= 1:
        raise ValueError("min_effect must be between 0 and 1")
    duplicate_ref = reference.columns[reference.columns.duplicated()].tolist()
    duplicate_cur = current.columns[current.columns.duplicated()].tolist()
    if duplicate_ref or duplicate_cur:
        raise ValueError("input frames must have unique column names")
    missing = [column for column in columns if column not in reference or column not in current]
    if missing:
        raise ValueError(f"columns missing from reference or current: {', '.join(missing)}")

    scipy_stats = optional_import("scipy.stats", "distribution drift checks", extra="stats")
    checks: list[DriftCheck] = []

    for column in columns:
        ref = reference[column]
        cur = current[column]
        ref_n, cur_n = len(ref), len(cur)
        ref_missing = int(ref.isna().sum())
        cur_missing = int(cur.isna().sum())
        ref_missing_rate = ref_missing / ref_n if ref_n else 0.0
        cur_missing_rate = cur_missing / cur_n if cur_n else 0.0
        missing_effect = abs(ref_missing_rate - cur_missing_rate)
        if ref_n < min_samples or cur_n < min_samples:
            missing_p = None
            missing_detail = (
                f"insufficient rows for missingness test ({ref_n} reference, {cur_n} current; "
                f"need {min_samples} each)"
            )
        else:
            missing_test = two_proportion_z(ref_missing, ref_n, cur_missing, cur_n, alpha)
            missing_p = float(missing_test.p_value)
            missing_detail = (
                f"missing rate {ref_missing_rate:.2%} → {cur_missing_rate:.2%} "
                f"({ref_n} → {cur_n} rows)"
            )
        checks.append(
            _grade(
                f"missingness:{column}",
                "two-proportion z",
                ref_n,
                cur_n,
                missing_effect,
                missing_p,
                missing_detail,
            )
        )

        ref_numeric = pd.api.types.is_numeric_dtype(ref.dtype) and not pd.api.types.is_bool_dtype(
            ref.dtype
        )
        cur_numeric = pd.api.types.is_numeric_dtype(cur.dtype) and not pd.api.types.is_bool_dtype(
            cur.dtype
        )
        if ref_numeric != cur_numeric:
            checks.append(
                DriftCheck(
                    f"distribution:{column}",
                    "fail",
                    "dtype change",
                    ref_n - ref_missing,
                    cur_n - cur_missing,
                    1.0,
                    None,
                    None,
                    f"column type changed ({ref.dtype} → {cur.dtype})",
                )
            )
            continue

        ref_values = ref.dropna()
        cur_values = cur.dropna()
        nonmissing_ref_n, nonmissing_cur_n = len(ref_values), len(cur_values)
        if ref_numeric:
            ref_array = pd.to_numeric(ref_values, errors="coerce").to_numpy(dtype=float)
            cur_array = pd.to_numeric(cur_values, errors="coerce").to_numpy(dtype=float)
            ref_nonfinite_n = int((~np.isfinite(ref_array)).sum())
            cur_nonfinite_n = int((~np.isfinite(cur_array)).sum())
            if ref_nonfinite_n or cur_nonfinite_n:
                checks.append(
                    DriftCheck(
                        f"finite-values:{column}",
                        "fail",
                        "finite-value validation",
                        nonmissing_ref_n,
                        nonmissing_cur_n,
                        None,
                        None,
                        None,
                        f"non-finite values: {ref_nonfinite_n} reference and "
                        f"{cur_nonfinite_n} current",
                    )
                )
            ref_array = ref_array[np.isfinite(ref_array)]
            cur_array = cur_array[np.isfinite(cur_array)]
        if nonmissing_ref_n < min_samples or nonmissing_cur_n < min_samples:
            checks.append(
                DriftCheck(
                    f"distribution:{column}",
                    "warn",
                    "insufficient sample",
                    nonmissing_ref_n,
                    nonmissing_cur_n,
                    None,
                    None,
                    None,
                    f"need at least {min_samples} non-missing values in each cohort",
                )
            )
            continue

        if ref_numeric:
            if len(ref_array) < min_samples or len(cur_array) < min_samples:
                checks.append(
                    DriftCheck(
                        f"distribution:{column}",
                        "warn",
                        "insufficient finite values",
                        len(ref_array),
                        len(cur_array),
                        None,
                        None,
                        None,
                        f"need at least {min_samples} finite values in each cohort",
                    )
                )
                continue
            result = scipy_stats.ks_2samp(
                ref_array, cur_array, alternative="two-sided", method="auto"
            )
            effect = float(result.statistic)
            p_value = float(result.pvalue)
            method = "two-sample KS"
            detail = (
                f"KS D={effect:.4f}; {len(ref_array)} reference and {len(cur_array)} current values"
            )
        else:
            categories = pd.Index(pd.unique(pd.concat([ref_values, cur_values], ignore_index=True)))
            ref_counts = ref_values.value_counts().reindex(categories, fill_value=0).to_numpy()
            cur_counts = cur_values.value_counts().reindex(categories, fill_value=0).to_numpy()
            table = np.vstack([ref_counts, cur_counts])
            if len(categories) == 1:
                effect, p_value = 0.0, 1.0
                sparse = False
            else:
                chi2, p_value, _, expected = scipy_stats.chi2_contingency(table, correction=False)
                effect = sqrt(float(chi2) / (int(table.sum()) * min(1, len(categories) - 1)))
                sparse = bool((expected < 5).any())
                p_value = None if sparse else float(p_value)
            method = "chi-square / Cramér's V"
            if sparse:
                detail = (
                    f"Cramér's V={effect:.4f}; sparse expected cells, so significance was withheld"
                )
            else:
                detail = (
                    f"Cramér's V={effect:.4f}; {len(categories)} categories "
                    f"({nonmissing_ref_n} reference, {nonmissing_cur_n} current)"
                )
        checks.append(
            _grade(
                f"distribution:{column}",
                method,
                nonmissing_ref_n,
                nonmissing_cur_n,
                effect,
                p_value,
                detail,
            )
        )

    _finish_grading(checks, alpha, min_effect)
    return DriftReport(checks, alpha, min_samples, min_effect)
