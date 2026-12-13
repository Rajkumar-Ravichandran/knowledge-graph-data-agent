"""Significance tests, confidence intervals, change detection and short-horizon forecasts.

Everything here runs on NumPy alone. SciPy is used when installed for exact Student-t tail
probabilities (otherwise a normal approximation is used, which is accurate at the sample sizes
operational metrics usually have). statsmodels is needed only for ``method="ets"`` forecasts.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

import numpy as np
import pandas as pd

from spa import periods
from spa.analytics import has_module, optional_import

Direction = Literal["higher_better", "lower_better", "neutral"]
Verdict = Literal[
    "improved",
    "worsened",
    "increased",
    "decreased",
    "no_significant_change",
    "insufficient_data",
]

# ---------------------------------------------------------------------------
# Distribution helpers
# ---------------------------------------------------------------------------


def _validate_open_unit_interval(value: float, name: str) -> None:
    if (
        not isinstance(value, (int, float, np.integer, np.floating))
        or not math.isfinite(value)
        or not 0 < value < 1
    ):
        raise ValueError(f"{name} must be finite and strictly between 0 and 1")


def normal_sf(z: float) -> float:
    """Upper-tail probability ``P(Z > z)`` of the standard normal."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def normal_ppf(p: float) -> float:
    """Inverse standard-normal CDF (Acklam's rational approximation, |error| < 1.2e-9)."""
    if not 0.0 < p < 1.0:
        raise ValueError("p must lie strictly between 0 and 1")
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    lo, hi = 0.02425, 1 - 0.02425
    if p < lo:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > hi:
        return -normal_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
        * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    )


def z_critical(confidence: float = 0.95) -> float:
    """Two-sided critical value of the standard normal for ``confidence``."""
    _validate_open_unit_interval(confidence, "confidence")
    return normal_ppf(1 - (1 - confidence) / 2)


def t_sf(t: float, dof: float) -> float:
    """Upper-tail Student-t probability; falls back to the normal when SciPy is absent."""
    if not math.isfinite(dof) or dof <= 0:
        return normal_sf(t)
    if has_module("scipy"):
        from scipy import stats as sps

        return float(sps.t.sf(t, dof))
    return normal_sf(t)


def t_critical(confidence: float, dof: float) -> float:
    """Two-sided Student-t critical value; normal critical value without SciPy."""
    _validate_open_unit_interval(confidence, "confidence")
    if has_module("scipy") and math.isfinite(dof) and dof > 0:
        from scipy import stats as sps

        return float(sps.t.ppf(1 - (1 - confidence) / 2, dof))
    return z_critical(confidence)


# ---------------------------------------------------------------------------
# Tests and intervals
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TestResult:
    """Result of a two-sample comparison.

    Attributes:
        test: Name of the test.
        estimate: Comparison minus base (difference in proportions or means).
        statistic: z or t statistic (NaN when undefined).
        p_value: Two-sided p-value (1.0 when the test cannot be run).
        ci: Confidence interval for ``estimate``.
        significant: ``p_value < alpha``.
        note: Why a degenerate case was handled specially, if it was.
    """

    __test__ = False  # not a pytest test class

    test: str
    estimate: float
    statistic: float
    p_value: float
    ci: tuple[float, float]
    significant: bool
    note: str = ""


def _validate_binomial_counts(k: int, n: int) -> None:
    if any(isinstance(value, bool) or not isinstance(value, (int, np.integer)) for value in (k, n)):
        raise ValueError("counts must be non-negative integers")
    if n < 0 or k < 0 or k > n:
        raise ValueError("need 0 <= k <= n")


def wilson_interval(k: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion ``k / n``.

    Well behaved at ``k = 0`` and ``k = n``. Returns ``(nan, nan)`` when ``n == 0``.
    """
    _validate_open_unit_interval(confidence, "confidence")
    _validate_binomial_counts(k, n)
    if n == 0:
        return (float("nan"), float("nan"))
    z = z_critical(confidence)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    lo = 0.0 if k == 0 else max(0.0, centre - half)
    hi = 1.0 if k == n else min(1.0, centre + half)
    return (lo, hi)


def two_proportion_z(
    k0: int,
    n0: int,
    k1: int,
    n1: int,
    alpha: float = 0.05,
) -> TestResult:
    """Two-proportion z-test of ``k1/n1`` against ``k0/n0``.

    The p-value uses the pooled standard error (the null hypothesis is equal proportions); the
    confidence interval uses the unpooled Wald standard error, widened to a Newcombe-style
    hybrid when either proportion sits at 0 or 1 so that zero-count cells do not produce a
    zero-width interval.
    """
    _validate_open_unit_interval(alpha, "alpha")
    _validate_binomial_counts(k0, n0)
    _validate_binomial_counts(k1, n1)
    if n0 == 0 or n1 == 0:
        return TestResult(
            "two_proportion_z",
            float("nan"),
            float("nan"),
            1.0,
            (float("nan"), float("nan")),
            False,
            "a group has no observations",
        )
    p0, p1 = k0 / n0, k1 / n1
    diff = p1 - p0
    pooled = (k0 + k1) / (n0 + n1)
    se_pool = math.sqrt(pooled * (1 - pooled) * (1 / n0 + 1 / n1))
    conf = 1 - alpha
    l0, u0 = wilson_interval(k0, n0, conf)
    l1, u1 = wilson_interval(k1, n1, conf)
    # Newcombe (1998) method 10: hybrid score interval for a difference.
    lo = diff - math.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)
    hi = diff + math.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)
    if se_pool == 0:
        return TestResult(
            "two_proportion_z",
            diff,
            0.0,
            1.0,
            (lo, hi),
            False,
            "both groups are all-0 or all-1; no variance",
        )
    z = diff / se_pool
    p = 2 * normal_sf(abs(z))
    return TestResult("two_proportion_z", diff, z, p, (lo, hi), p < alpha)


def _validate_welch_summary_inputs(
    mean0: float, sd0: float, n0: int, mean1: float, sd1: float, n1: int
) -> None:
    if any(isinstance(n, bool) or not isinstance(n, (int, np.integer)) or n < 0 for n in (n0, n1)):
        raise ValueError("sample sizes must be non-negative integers")
    if not all(math.isfinite(value) for value in (mean0, sd0, mean1, sd1)):
        raise ValueError("means and standard deviations must be finite")
    if sd0 < 0 or sd1 < 0:
        raise ValueError("standard deviations must be non-negative")


def _insufficient_welch_result() -> TestResult:
    return TestResult(
        "welch_t",
        float("nan"),
        float("nan"),
        1.0,
        (float("nan"), float("nan")),
        False,
        "need at least 2 per group",
    )


def welch_from_summary(
    mean0: float,
    sd0: float,
    n0: int,
    mean1: float,
    sd1: float,
    n1: int,
    alpha: float = 0.05,
) -> TestResult:
    """Welch's unequal-variance t-test from finite summary stats and integer sample sizes."""
    _validate_open_unit_interval(alpha, "alpha")
    _validate_welch_summary_inputs(mean0, sd0, n0, mean1, sd1, n1)
    if n0 < 2 or n1 < 2:
        return _insufficient_welch_result()
    v0, v1 = sd0**2 / n0, sd1**2 / n1
    se = math.sqrt(v0 + v1)
    diff = mean1 - mean0
    if se == 0:
        stat = math.copysign(math.inf, diff) if diff else 0.0
        return TestResult(
            "welch_t",
            diff,
            stat,
            0.0 if diff else 1.0,
            (diff, diff),
            bool(diff),
            "zero variance in both groups",
        )
    dof = (v0 + v1) ** 2 / (v0**2 / (n0 - 1) + v1**2 / (n1 - 1)) if (v0 + v1) else float("inf")
    t = diff / se
    p = min(1.0, 2 * t_sf(abs(t), dof))
    crit = t_critical(1 - alpha, dof)
    return TestResult("welch_t", diff, t, p, (diff - crit * se, diff + crit * se), p < alpha)


def welch_t(a: Sequence[float], b: Sequence[float], alpha: float = 0.05) -> TestResult:
    """Welch's t-test of mean(b) against mean(a); drops NaNs and rejects infinities."""
    _validate_open_unit_interval(alpha, "alpha")
    x = np.asarray(a, float)
    y = np.asarray(b, float)
    if x.ndim != 1 or y.ndim != 1:
        raise ValueError("observations must be one-dimensional")
    if np.isinf(x).any() or np.isinf(y).any():
        raise ValueError("observations must not contain infinity")
    x, y = x[~np.isnan(x)], y[~np.isnan(y)]
    if len(x) == 0 or len(y) == 0:
        return _insufficient_welch_result()
    sd0 = float(x.std(ddof=1)) if len(x) > 1 else 0.0
    sd1 = float(y.std(ddof=1)) if len(y) > 1 else 0.0
    return welch_from_summary(
        float(x.mean()) if len(x) else float("nan"),
        sd0,
        len(x),
        float(y.mean()) if len(y) else float("nan"),
        sd1,
        len(y),
        alpha,
    )


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BootstrapResult:
    """Bootstrap confidence interval.

    Attributes:
        estimate: Statistic on the original sample.
        ci: Interval at ``confidence``.
        se: Standard deviation of the bootstrap replicates.
        n_boot: Number of replicates.
        confidence: Interval coverage.
        method: ``percentile`` or ``basic``.
    """

    estimate: float
    ci: tuple[float, float]
    se: float
    n_boot: int
    confidence: float
    method: str


def _interval(reps: np.ndarray, est: float, confidence: float, method: str) -> tuple[float, float]:
    a = (1 - confidence) / 2
    lo, hi = np.quantile(reps, [a, 1 - a])
    if method == "percentile":
        return (float(lo), float(hi))
    if method == "basic":
        return (float(2 * est - hi), float(2 * est - lo))
    raise ValueError("method must be 'percentile' or 'basic'")


def _validate_bootstrap_options(n_boot: int, confidence: float, method: str) -> None:
    if isinstance(n_boot, bool) or not isinstance(n_boot, (int, np.integer)) or n_boot < 2:
        raise ValueError("n_boot must be an integer of at least 2")
    _validate_open_unit_interval(confidence, "confidence")
    if method not in ("percentile", "basic"):
        raise ValueError("method must be 'percentile' or 'basic'")


def _finite_statistic(statistic: Callable[[np.ndarray], float], sample: np.ndarray) -> float:
    value = float(statistic(sample))
    if not math.isfinite(value):
        raise ValueError("statistic results must be finite")
    return value


def bootstrap_ci(
    data: Sequence[float] | np.ndarray,
    statistic: Callable[[np.ndarray], float] = np.mean,
    n_boot: int = 2000,
    confidence: float = 0.95,
    method: str = "percentile",
    seed: int | None = 0,
) -> BootstrapResult:
    """Nonparametric bootstrap CI for ``statistic(data)``.

    ``data`` may be 1-D (observations) or 2-D (rows resampled together, for example
    ``[numerator, denominator]`` pairs with ``statistic=lambda x: x[:, 0].sum() / x[:, 1].sum()``).
    """
    _validate_bootstrap_options(n_boot, confidence, method)
    arr = np.asarray(data, float)
    if len(arr) == 0:
        raise ValueError("bootstrap needs at least one observation")
    if not np.isfinite(arr).all():
        raise ValueError("bootstrap observations must be finite")
    rng = np.random.default_rng(seed)
    est = _finite_statistic(statistic, arr)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    reps = np.array([_finite_statistic(statistic, arr[i]) for i in idx], float)
    return BootstrapResult(
        est,
        _interval(reps, est, confidence, method),
        float(reps.std(ddof=1)),
        n_boot,
        confidence,
        method,
    )


def bootstrap_diff_ci(
    a: Sequence[float],
    b: Sequence[float],
    statistic: Callable[[np.ndarray], float] = np.mean,
    n_boot: int = 2000,
    confidence: float = 0.95,
    method: str = "percentile",
    seed: int | None = 0,
) -> BootstrapResult:
    """Bootstrap CI for ``statistic(b) - statistic(a)``, resampling each group independently."""
    _validate_bootstrap_options(n_boot, confidence, method)
    x, y = np.asarray(a, float), np.asarray(b, float)
    if len(x) == 0 or len(y) == 0:
        raise ValueError("both groups need observations")
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("bootstrap observations must be finite")
    rng = np.random.default_rng(seed)
    est = _finite_statistic(statistic, y) - _finite_statistic(statistic, x)
    if not math.isfinite(est):
        raise ValueError("statistic results must be finite")
    reps = np.empty(n_boot)
    for i in range(n_boot):
        reps[i] = _finite_statistic(
            statistic, y[rng.integers(0, len(y), len(y))]
        ) - _finite_statistic(statistic, x[rng.integers(0, len(x), len(x))])
        if not math.isfinite(reps[i]):
            raise ValueError("statistic results must be finite")
    return BootstrapResult(
        est,
        _interval(reps, est, confidence, method),
        float(reps.std(ddof=1)),
        n_boot,
        confidence,
        method,
    )


# ---------------------------------------------------------------------------
# Change significance
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ChangeResult:
    """Direction-aware verdict on a period-over-period change.

    Attributes:
        metric: Metric name (free text).
        prior: Prior-period value.
        current: Current-period value.
        change: ``current - prior``.
        relative_change: ``change / |prior|`` (NaN when prior is zero), so its sign follows
            the move even when the prior is negative.
        test: The underlying :class:`TestResult` (``None`` when data were insufficient).
        verdict: ``improved`` / ``worsened`` for directional metrics, ``increased`` /
            ``decreased`` for neutral ones, else ``no_significant_change`` or
            ``insufficient_data``.
    """

    metric: str
    prior: float
    current: float
    change: float
    relative_change: float
    test: TestResult | None
    verdict: Verdict

    @property
    def significant(self) -> bool:
        return self.test is not None and self.test.significant


def _verdict(diff: float, significant: bool, direction: Direction) -> Verdict:
    if direction not in ("higher_better", "lower_better", "neutral"):
        raise ValueError(f"unknown direction {direction!r}")
    if not significant or diff == 0:
        return "no_significant_change"
    if direction == "neutral":
        return "increased" if diff > 0 else "decreased"
    good = diff > 0 if direction == "higher_better" else diff < 0
    return "improved" if good else "worsened"


def _validate_min_n(min_n: int) -> None:
    if isinstance(min_n, bool) or not isinstance(min_n, (int, np.integer)) or min_n < 0:
        raise ValueError("min_n must be a non-negative integer")


def proportion_change(
    k_prior: int,
    n_prior: int,
    k_current: int,
    n_current: int,
    direction: Direction = "higher_better",
    metric: str = "rate",
    alpha: float = 0.05,
    min_n: int = 30,
) -> ChangeResult:
    """Is the move in a rate metric (``k / n``) between two periods real, and is it good?

    Args:
        k_prior: Successes in the prior period (for example resolved contacts).
        n_prior: Trials in the prior period.
        k_current: Successes in the current period.
        n_current: Trials in the current period.
        direction: ``higher_better``, ``lower_better`` or ``neutral``.
        metric: Label carried into the result.
        alpha: Significance level.
        min_n: Below this many trials in either period the verdict is ``insufficient_data``.
    """
    if direction not in ("higher_better", "lower_better", "neutral"):
        raise ValueError(f"unknown direction {direction!r}")
    _validate_open_unit_interval(alpha, "alpha")
    _validate_min_n(min_n)
    _validate_binomial_counts(k_prior, n_prior)
    _validate_binomial_counts(k_current, n_current)
    p0 = k_prior / n_prior if n_prior else float("nan")
    p1 = k_current / n_current if n_current else float("nan")
    diff = p1 - p0
    rel = diff / abs(p0) if p0 else float("nan")
    if n_prior < min_n or n_current < min_n:
        return ChangeResult(metric, p0, p1, diff, rel, None, "insufficient_data")
    test = two_proportion_z(k_prior, n_prior, k_current, n_current, alpha)
    return ChangeResult(
        metric, p0, p1, diff, rel, test, _verdict(diff, test.significant, direction)
    )


def mean_change(
    mean_prior: float,
    sd_prior: float,
    n_prior: int,
    mean_current: float,
    sd_current: float,
    n_current: int,
    direction: Direction = "higher_better",
    metric: str = "mean",
    alpha: float = 0.05,
    min_n: int = 30,
) -> ChangeResult:
    """Direction-aware Welch test for a change in a mean metric (for example handle time)."""
    if direction not in ("higher_better", "lower_better", "neutral"):
        raise ValueError(f"unknown direction {direction!r}")
    _validate_open_unit_interval(alpha, "alpha")
    _validate_min_n(min_n)
    _validate_welch_summary_inputs(
        mean_prior, sd_prior, n_prior, mean_current, sd_current, n_current
    )
    diff = mean_current - mean_prior
    rel = diff / abs(mean_prior) if mean_prior else float("nan")
    if n_prior < min_n or n_current < min_n:
        return ChangeResult(metric, mean_prior, mean_current, diff, rel, None, "insufficient_data")
    test = welch_from_summary(
        mean_prior, sd_prior, n_prior, mean_current, sd_current, n_current, alpha
    )
    return ChangeResult(
        metric,
        mean_prior,
        mean_current,
        diff,
        rel,
        test,
        _verdict(diff, test.significant, direction),
    )


def wow_change(
    weekly: pd.DataFrame,
    numerator: str,
    denominator: str,
    week_col: str = "week",
    direction: Direction = "higher_better",
    metric: str = "rate",
    alpha: float = 0.05,
    min_n: int = 30,
) -> ChangeResult:
    """Week-over-week significance for the last two weeks of a weekly rate table.

    ``weekly`` holds one row per week (or several rows per week, which are summed) with
    count columns ``numerator`` and ``denominator``.
    """
    if direction not in ("higher_better", "lower_better", "neutral"):
        raise ValueError(f"unknown direction {direction!r}")
    _validate_open_unit_interval(alpha, "alpha")
    _validate_min_n(min_n)
    try:
        raw_counts = weekly[[numerator, denominator]].to_numpy(dtype=float)
    except (TypeError, ValueError) as error:
        raise ValueError("weekly counts must be finite non-negative integers") from error
    if (
        not np.isfinite(raw_counts).all()
        or np.any(raw_counts < 0)
        or np.any(raw_counts != np.floor(raw_counts))
    ):
        raise ValueError("weekly counts must be finite non-negative integers")
    if weekly[week_col].isna().any():
        raise ValueError("week labels must be present and date-like")
    week_dates = []
    for label in weekly[week_col]:
        if not isinstance(label, (str, date, pd.Timestamp, np.datetime64)):
            raise ValueError("week labels must be present and date-like")
        try:
            parsed = pd.Timestamp(label)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("week labels must be present and date-like") from None
        if pd.isna(parsed):
            raise ValueError("week labels must be present and date-like")
        week_date = parsed.date()
        if week_date.weekday() != periods.WEEK_START:
            raise ValueError(f"week labels must use {periods.WEEK_START_NAME}-start dates")
        week_dates.append(week_date)
    labelled = weekly.assign(**{week_col: week_dates})
    agg = labelled.groupby(week_col)[[numerator, denominator]].sum().sort_index()
    aggregate_counts = agg[[numerator, denominator]].to_numpy(dtype=float)
    if (
        not np.isfinite(aggregate_counts).all()
        or np.any(aggregate_counts < 0)
        or np.any(aggregate_counts != np.floor(aggregate_counts))
    ):
        raise ValueError("weekly counts must be finite non-negative integers")
    if len(agg) < 2:
        return ChangeResult(
            metric,
            float("nan"),
            float("nan"),
            float("nan"),
            float("nan"),
            None,
            "insufficient_data",
        )
    if agg.index[-1] - agg.index[-2] != timedelta(days=7):
        raise ValueError("the last two weekly buckets must be consecutive weeks")
    prior, cur = agg.iloc[-2], agg.iloc[-1]
    return proportion_change(
        int(prior[numerator]),
        int(prior[denominator]),
        int(cur[numerator]),
        int(cur[denominator]),
        direction,
        metric,
        alpha,
        min_n,
    )


# ---------------------------------------------------------------------------
# Multiple comparisons
# ---------------------------------------------------------------------------


def adjust_pvalues(p_values: Sequence[float], method: str = "holm") -> np.ndarray:
    """Adjust p-values for multiple comparisons.

    Args:
        p_values: Raw p-values.
        method: ``bonferroni``, ``holm`` (step-down, controls FWER) or ``fdr_bh``
            (Benjamini-Hochberg, controls the false discovery rate).

    Returns:
        Adjusted p-values in the input order, capped at 1.
    """
    p = np.asarray(p_values, float)
    if p.ndim != 1:
        raise ValueError("p-values must be a one-dimensional sequence")
    if method not in ("bonferroni", "holm", "fdr_bh"):
        raise ValueError("method must be 'bonferroni', 'holm' or 'fdr_bh'")
    m = len(p)
    if m == 0:
        return p
    if np.any(~np.isfinite(p)) or np.any((p < 0) | (p > 1)):
        raise ValueError("p-values must be finite and lie in [0, 1]")
    order = np.argsort(p)
    ranked = p[order]
    if method == "bonferroni":
        return np.minimum(p * m, 1.0)
    if method == "holm":
        stepped = np.maximum.accumulate((m - np.arange(m)) * ranked)
    elif method == "fdr_bh":
        raw = m / np.arange(1, m + 1) * ranked
        stepped = np.minimum.accumulate(raw[::-1])[::-1]
    out = np.empty(m)
    out[order] = np.minimum(stepped, 1.0)
    return out


def reject(p_values: Sequence[float], alpha: float = 0.05, method: str = "holm") -> np.ndarray:
    """Boolean mask of hypotheses rejected after :func:`adjust_pvalues`."""
    _validate_open_unit_interval(alpha, "alpha")
    return adjust_pvalues(p_values, method) < alpha


# ---------------------------------------------------------------------------
# Forecasting to period end
# ---------------------------------------------------------------------------


@dataclass
class ForecastResult:
    """Projection of a daily series to the end of a reporting period.

    Attributes:
        method: Forecast method used.
        forecast: Frame with ``date``, ``forecast``, ``lower``, ``upper`` for unobserved days.
        observed_total: Sum of observed values inside the period.
        projected_total: ``observed_total`` plus the sum of the forecast.
        projected_interval: Approximate interval for ``projected_total``.
        days_observed: Observed days inside the period.
        days_remaining: Forecast horizon in days.
    """

    method: str
    forecast: pd.DataFrame = field(repr=False)
    observed_total: float
    projected_total: float
    projected_interval: tuple[float, float]
    days_observed: int
    days_remaining: int


def _ses(y: np.ndarray, h: int) -> tuple[np.ndarray, float]:
    best = (math.inf, 0.5, y[0])
    for alpha in np.linspace(0.05, 0.95, 19):
        level, sse = y[0], 0.0
        for v in y[1:]:
            sse += (v - level) ** 2
            level = alpha * v + (1 - alpha) * level
        if sse < best[0]:
            best = (sse, alpha, level)
    sse, _, level = best
    sigma = math.sqrt(sse / max(len(y) - 1, 1))
    return np.full(h, level), sigma


def forecast_to_period_end(
    series: pd.Series,
    period_end: date | str | pd.Timestamp,
    period_start: date | str | pd.Timestamp | None = None,
    method: Literal["seasonal_naive", "ses", "ets"] = "seasonal_naive",
    season_length: int = 7,
    confidence: float = 0.8,
) -> ForecastResult:
    """Project a daily series (for example contact volume) to ``period_end``.

    Args:
        series: Daily values indexed by date; observations after ``period_end`` are ignored,
            and missing days inside the range are treated as zero only if explicitly reindexed.
        period_end: Last day of the reporting period (inclusive).
        period_start: First day of the period; defaults to the first of ``period_end``'s month.
        method: ``seasonal_naive`` (repeat the last full season), ``ses`` (simple exponential
            smoothing, NumPy only) or ``ets`` (additive Holt-Winters via statsmodels).
        season_length: Season length in days for ``seasonal_naive`` and ``ets``.
        confidence: Coverage of the forecast intervals.

    Raises:
        ValueError: If the input period or series is invalid, or the series is too short for
            the selected method.
        MissingDependency: If ``method="ets"`` and statsmodels is not installed.
    """
    if method not in ("seasonal_naive", "ses", "ets"):
        raise ValueError("method must be 'seasonal_naive', 'ses' or 'ets'")
    if (
        isinstance(season_length, bool)
        or not isinstance(season_length, (int, np.integer))
        or season_length <= 0
    ):
        raise ValueError("season_length must be a positive integer")
    if series.empty:
        raise ValueError("forecast needs at least one observation")
    s = series.copy()
    s.index = pd.to_datetime(s.index)
    s = s.sort_index().astype(float)
    if s.index.hasnans:
        raise ValueError("forecast index must contain valid dates")
    if not np.isfinite(s.to_numpy()).all():
        raise ValueError("forecast values must be finite")
    try:
        end = pd.Timestamp(period_end)
        start = pd.Timestamp(period_start) if period_start is not None else end.replace(day=1)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("forecast period dates must be valid") from error
    if pd.isna(start) or pd.isna(end):
        raise ValueError("forecast period dates must be valid")
    if start > end:
        raise ValueError("period_start must be on or before period_end")
    s = s[s.index <= end]
    if s.empty:
        raise ValueError("forecast has no observations on or before period_end")
    last = s.index.max()
    horizon_idx = pd.date_range(last + pd.Timedelta(days=1), end, freq="D")
    h = len(horizon_idx)
    z = z_critical(confidence)
    y = s.to_numpy()

    if h == 0:
        fc = np.array([])
        sd = np.array([])
    elif method == "seasonal_naive":
        m = season_length
        if len(y) < 2 * m:
            raise ValueError(f"seasonal_naive needs at least {2 * m} observations")
        last_season = y[-m:]
        fc = np.array([last_season[i % m] for i in range(h)])
        resid = y[m:] - y[:-m]
        sigma = float(np.std(resid, ddof=1)) if len(resid) > 1 else 0.0
        sd = sigma * np.sqrt(np.floor(np.arange(h) / m) + 1)
    elif method == "ses":
        if len(y) < 3:
            raise ValueError("ses needs at least 3 observations")
        fc, sigma = _ses(y, h)
        sd = sigma * np.sqrt(1 + np.arange(h) * 0.25)
    elif method == "ets":
        hw = optional_import("statsmodels.tsa.holtwinters", "ETS forecasting")
        if len(y) < 2 * season_length:
            raise ValueError(f"ets needs at least {2 * season_length} observations")
        model = hw.ExponentialSmoothing(
            y, trend=None, seasonal="add", seasonal_periods=season_length
        ).fit()
        fc = np.asarray(model.forecast(h), float)
        sigma = float(np.std(np.asarray(model.resid, float), ddof=1))
        sd = sigma * np.sqrt(1 + np.arange(h) * 0.25)
    # Days between the last observation and `start` are forecast (the season must continue
    # through them) but are outside the period, so they count towards nothing.
    keep = np.asarray(horizon_idx >= start, bool)
    fc, sd, horizon_idx = fc[keep], sd[keep], horizon_idx[keep]
    h = len(horizon_idx)
    frame = pd.DataFrame(
        {"date": horizon_idx, "forecast": fc, "lower": fc - z * sd, "upper": fc + z * sd}
    )
    in_period = s[(s.index >= start) & (s.index <= end)]
    observed = float(in_period.sum())
    total = observed + float(fc.sum())
    total_sd = float(np.sqrt(np.sum(sd**2))) if h else 0.0
    return ForecastResult(
        method,
        frame,
        observed,
        total,
        (total - z * total_sd, total + z * total_sd),
        len(in_period),
        h,
    )


__all__ = [
    "BootstrapResult",
    "ChangeResult",
    "ForecastResult",
    "TestResult",
    "adjust_pvalues",
    "bootstrap_ci",
    "bootstrap_diff_ci",
    "forecast_to_period_end",
    "mean_change",
    "normal_ppf",
    "normal_sf",
    "proportion_change",
    "reject",
    "t_critical",
    "t_sf",
    "two_proportion_z",
    "welch_from_summary",
    "welch_t",
    "wilson_interval",
    "wow_change",
    "z_critical",
]
