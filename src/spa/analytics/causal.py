"""Causal effect estimators behind a Modeling Brief gate.

Every estimator takes a :class:`ModelingBrief` and refuses to run until the brief has been
confirmed by a person (:meth:`ModelingBrief.confirm`). The brief records the question, the
estimand, the identifying assumptions and the columns, so a causal number is never produced
without its assumptions written down first.

Estimators (NumPy/pandas only unless noted):

* :func:`did_twfe` -- difference-in-differences with unit and time fixed effects.
* :func:`event_study` -- dynamic TWFE with relative-time dummies and a joint pre-trend test.
* :func:`staggered_did` -- group-time ATT(g, t) in the style of Callaway and Sant'Anna (2021)
  with never-treated or not-yet-treated controls, simple and dynamic aggregation, and a unit
  bootstrap for standard errors.
* :func:`psm_att` -- propensity-score matching with standardized-mean-difference diagnostics.
* :func:`iv_2sls` -- two-stage least squares with a first-stage F statistic.
* :func:`dml` -- double/debiased machine learning (econml when installed, otherwise a
  cross-fitted partialling-out estimator on scikit-learn).
* :func:`robustness_value` and :func:`e_value` -- sensitivity to unobserved confounding.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import numpy as np
import pandas as pd

from spa.analytics import has_module, optional_import
from spa.analytics.stats import normal_sf, t_critical, t_sf, z_critical
from spa.errors import SpaError

METHODS = ("did", "event_study", "staggered_did", "psm", "iv", "dml")


# ---------------------------------------------------------------------------
# Modeling Brief gate
# ---------------------------------------------------------------------------


class BriefNotConfirmed(SpaError):
    """The Modeling Brief is incomplete or has not been confirmed by a person."""


class BriefMismatch(SpaError):
    """The estimator call does not match what the confirmed Modeling Brief describes."""


@dataclass
class ModelingBrief:
    """What is being estimated, how, and under which assumptions.

    Attributes:
        question: The causal question in plain language.
        estimand: Target quantity, for example ``"ATT"`` or ``"ATE"``.
        method: One of :data:`METHODS`.
        treatment: Treatment column.
        outcome: Outcome column.
        assumptions: Identifying assumptions the analyst accepts (parallel trends, exclusion
            restriction, no unmeasured confounding given covariates, ...).
        unit: Unit identifier column (panel methods).
        time: Time period column (panel methods).
        covariates: Adjustment covariates.
        population: Who the estimate applies to.
        notes: Free text (data window, known threats, planned robustness checks).
        confirmed: Set by :meth:`confirm`; estimators refuse to run while ``False``.
        confirmed_by: Who confirmed the brief.
        confirmed_at: ISO-8601 UTC timestamp of the confirmation.
    """

    question: str
    estimand: str
    method: str
    treatment: str
    outcome: str
    assumptions: list[str] = field(default_factory=list)
    unit: str | None = None
    time: str | None = None
    covariates: list[str] = field(default_factory=list)
    population: str = ""
    notes: str = ""
    confirmed: bool = False
    confirmed_by: str | None = None
    confirmed_at: str | None = None

    def missing_fields(self) -> list[str]:
        """Fields that must be filled before the brief can be confirmed."""
        missing = [
            n
            for n in ("question", "estimand", "method", "treatment", "outcome")
            if not str(getattr(self, n) or "").strip()
        ]
        if not self.assumptions:
            missing.append("assumptions")
        if self.method and self.method not in METHODS:
            missing.append(f"method (must be one of {', '.join(METHODS)})")
        if self.method in ("did", "event_study", "staggered_did") and not (self.unit and self.time):
            missing.append("unit and time (panel method)")
        return missing

    def confirm(self, by: str) -> ModelingBrief:
        """Mark the brief confirmed by ``by``; raises if required fields are missing."""
        missing = self.missing_fields()
        if missing:
            raise BriefNotConfirmed("cannot confirm brief; missing: " + ", ".join(missing))
        if not by.strip():
            raise BriefNotConfirmed("confirmation needs the name of the person confirming")
        self.confirmed = True
        self.confirmed_by = by
        self.confirmed_at = datetime.now(UTC).isoformat(timespec="seconds")
        return self

    def to_markdown(self) -> str:
        """Render the brief for review before confirmation."""
        lines = [
            "## Modeling Brief",
            f"- **Question:** {self.question}",
            f"- **Estimand:** {self.estimand}",
            f"- **Method:** {self.method}",
            f"- **Treatment / outcome:** `{self.treatment}` / `{self.outcome}`",
        ]
        if self.unit or self.time:
            lines.append(f"- **Panel:** unit `{self.unit}`, time `{self.time}`")
        if self.covariates:
            lines.append("- **Covariates:** " + ", ".join(f"`{c}`" for c in self.covariates))
        if self.population:
            lines.append(f"- **Population:** {self.population}")
        lines.append("- **Assumptions:**")
        lines += [f"  - {a}" for a in self.assumptions] or ["  - (none stated)"]
        if self.notes:
            lines.append(f"- **Notes:** {self.notes}")
        status = (
            f"confirmed by {self.confirmed_by} at {self.confirmed_at}"
            if self.confirmed
            else "NOT CONFIRMED"
        )
        lines.append(f"- **Status:** {status}")
        return "\n".join(lines)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def require_confirmed(
    brief: ModelingBrief | None,
    method: str,
    df: pd.DataFrame | None = None,
    columns: Sequence[str | None] = (),
) -> None:
    """Gate every estimator: the brief must exist, be confirmed and match the call.

    Raises:
        BriefNotConfirmed: No brief, or the brief is not confirmed.
        BriefMismatch: The brief names a different method, or columns are missing from ``df``.
    """
    if brief is None:
        raise BriefNotConfirmed(
            "a confirmed ModelingBrief is required before estimation; draft one, show it with "
            "brief.to_markdown(), and call brief.confirm(by=...) after review"
        )
    if not brief.confirmed:
        raise BriefNotConfirmed(
            "the ModelingBrief has not been confirmed; review brief.to_markdown() and call "
            "brief.confirm(by=...)"
        )
    if brief.method != method:
        raise BriefMismatch(f"brief is for method {brief.method!r}, but {method!r} was called")
    if df is not None:
        absent = [c for c in columns if c and c not in df.columns]
        if absent:
            raise BriefMismatch(f"columns not in the data: {absent}")


def _pick(name: str, given: str | None, from_brief: str | None) -> str:
    value = given or from_brief
    if not value:
        raise BriefMismatch(f"{name} column not given and not set on the brief")
    if given and from_brief and given != from_brief:
        raise BriefMismatch(f"{name} {given!r} differs from the brief's {from_brief!r}")
    return value


def _finite_outcome_values(data: pd.DataFrame, column: str) -> np.ndarray:
    """Return an outcome array or reject non-finite values with a column-specific error."""
    values = data[column].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError(f"outcome column '{column}' must contain only finite values")
    return values


def _validate_binary_treatment(values: np.ndarray) -> None:
    """Reject treatment columns that cannot represent the documented 0/1 contrast."""
    if not np.isfinite(values).all() or not np.isin(values, (0.0, 1.0)).all():
        raise ValueError("treatment must be a finite binary indicator containing only 0 and 1")
    if not np.any(values == 0) or not np.any(values == 1):
        raise ValueError("treatment must include both control (0) and treated (1) observations")


def _validate_panel_keys(df: pd.DataFrame, unit: str, time: str) -> None:
    """Require an unambiguous unit-period row key before panel estimation."""
    if df[[unit, time]].isna().any().any():
        raise ValueError("unit and time identifiers must not be missing")
    if df.duplicated([unit, time]).any():
        raise ValueError(
            "panel estimators require one row per unit-period; aggregate duplicates first"
        )


def _validate_unit_constant(df: pd.DataFrame, unit: str, column: str, label: str) -> None:
    """Require a unit-level label (such as first treatment cohort) to be time-invariant."""
    counts = df.groupby(unit, dropna=False)[column].nunique(dropna=False)
    if counts.gt(1).any():
        raise ValueError(f"each unit must have one consistent {label}")


def _validate_period_labels(times: np.ndarray, cohorts: np.ndarray) -> None:
    """Reject invalid infinities while allowing +inf to mark never-treated units."""
    if not np.isfinite(times).all():
        raise ValueError("time labels must be finite")
    if np.isneginf(cohorts).any():
        raise ValueError(
            "cohort labels must not be negative infinity; use NaN or positive infinity"
        )


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class EstimateResult:
    """A point estimate with uncertainty.

    Attributes:
        method: Estimator name.
        estimate: Point estimate of the estimand.
        se: Standard error; NaN when it could not be estimated (no bootstrap replicates, a
            single matched pair, a degenerate fit).
        ci: Confidence interval (NaN bounds when ``se`` is NaN).
        p_value: Two-sided p-value against zero (NaN when ``se`` is NaN).
        n_obs: Observations used.
        details: Method-specific diagnostics.
        alpha: Significance level the interval and :attr:`significant` use.
    """

    method: str
    estimate: float
    se: float
    ci: tuple[float, float]
    p_value: float
    n_obs: int
    details: dict[str, Any] = field(default_factory=dict)
    alpha: float = 0.05

    @property
    def significant(self) -> bool:
        """Only a finite p-value below ``alpha`` is significant; no SE means no evidence."""
        return math.isfinite(self.p_value) and self.p_value < self.alpha


def _result(
    method: str, est: float, se: float, dof: float, n: int, alpha: float, **details: Any
) -> EstimateResult:
    nan = float("nan")
    if se > 0 and math.isfinite(se):
        t = est / se
        p = min(1.0, 2 * t_sf(abs(t), dof))
        crit = t_critical(1 - alpha, dof)
        ci = (est - crit * se, est + crit * se)
    else:
        se, p, ci = nan, nan, (nan, nan)
    return EstimateResult(
        method,
        float(est),
        float(se),
        ci,
        float(p),
        int(n),
        dict(details),
        alpha,
    )


def _chi2_sf(x: float, k: int) -> float:
    if has_module("scipy"):
        from scipy import stats as sps

        return float(sps.chi2.sf(x, k))
    # Wilson-Hilferty cube-root normal approximation.
    z = ((x / k) ** (1 / 3) - (1 - 2 / (9 * k))) / math.sqrt(2 / (9 * k))
    return normal_sf(z)


# ---------------------------------------------------------------------------
# Linear algebra helpers
# ---------------------------------------------------------------------------


def _ols(
    X: np.ndarray, y: np.ndarray, clusters: np.ndarray | None = None, absorbed: int = 0
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """OLS with cluster-robust (CR1) or HC1 covariance.

    ``absorbed`` counts fixed-effect parameters removed by demeaning that are *not* nested in
    the clusters; it enters the small-sample correction.
    """
    n, k = X.shape
    xtx_inv = np.linalg.pinv(X.T @ X)
    beta = xtx_inv @ X.T @ y
    u = y - X @ beta
    k_eff = k + absorbed
    if clusters is not None:
        scores = pd.DataFrame(X * u[:, None]).groupby(clusters).sum().to_numpy()
        g = scores.shape[0]
        meat = scores.T @ scores
        adj = (g / max(g - 1, 1)) * ((n - 1) / max(n - k_eff, 1))
        dof = float(max(g - 1, 1))
    else:
        meat = (X * (u**2)[:, None]).T @ X
        adj = n / max(n - k_eff, 1)
        dof = float(max(n - k_eff, 1))
    V = adj * xtx_inv @ meat @ xtx_inv
    return beta, V, u, dof


def _demean_twoway(
    M: np.ndarray, a: np.ndarray, b: np.ndarray, tol: float = 1e-10, max_iter: int = 500
) -> np.ndarray:
    """Remove two sets of fixed effects by alternating projections (works on unbalanced panels)."""
    Z = np.asarray(M, float).copy()
    ga, gb = pd.Index(a), pd.Index(b)
    for _ in range(max_iter):
        prev = Z
        Z = Z - pd.DataFrame(Z).groupby(ga).transform("mean").to_numpy()
        Z = Z - pd.DataFrame(Z).groupby(gb).transform("mean").to_numpy()
        if np.max(np.abs(Z - prev)) < tol:
            break
    return Z


# ---------------------------------------------------------------------------
# Difference-in-differences and event study
# ---------------------------------------------------------------------------


def did_twfe(
    df: pd.DataFrame,
    *,
    brief: ModelingBrief,
    outcome: str | None = None,
    treatment: str | None = None,
    unit: str | None = None,
    time: str | None = None,
    covariates: Sequence[str] | None = None,
    alpha: float = 0.05,
) -> EstimateResult:
    """Two-way fixed-effects DiD: ``y_it = a_i + l_t + b * D_it + X_it g + e_it``.

    ``treatment`` is the 0/1 indicator ``D_it`` (treated unit in a post period); both values
    must appear in the analysis sample. Standard
    errors are clustered by unit. With staggered adoption and heterogeneous effects TWFE can
    be biased; use :func:`staggered_did` there.
    """
    require_confirmed(brief, "did")
    y_col = _pick("outcome", outcome, brief.outcome if brief else None)
    d_col = _pick("treatment", treatment, brief.treatment if brief else None)
    u_col = _pick("unit", unit, brief.unit if brief else None)
    t_col = _pick("time", time, brief.time if brief else None)
    covs = list(covariates if covariates is not None else (brief.covariates if brief else []))
    require_confirmed(brief, "did", df, [y_col, d_col, u_col, t_col, *covs])

    _validate_panel_keys(df, u_col, t_col)
    data = df[[y_col, d_col, u_col, t_col, *covs]].dropna()
    _finite_outcome_values(data, y_col)
    treatment_values = data[d_col].to_numpy(float)
    _validate_binary_treatment(treatment_values)
    M = data[[y_col, d_col, *covs]].to_numpy(float)
    Z = _demean_twoway(M, data[u_col].to_numpy(), data[t_col].to_numpy())
    y, X = Z[:, 0], Z[:, 1:]
    n_t = data[t_col].nunique()
    beta, V, _, dof = _ols(X, y, clusters=data[u_col].to_numpy(), absorbed=n_t - 1)
    return _result(
        "did_twfe",
        beta[0],
        math.sqrt(max(V[0, 0], 0.0)),
        dof,
        len(data),
        alpha,
        n_units=int(data[u_col].nunique()),
        n_periods=int(n_t),
        covariates=covs,
    )


@dataclass
class EventStudyResult:
    """Dynamic treatment effects relative to the reference period.

    Attributes:
        coefficients: Frame with ``rel_time``, ``estimate``, ``se``, ``ci_low``, ``ci_high``.
        pretrend_stat: Wald statistic for all pre-period coefficients jointly zero.
        pretrend_p: p-value of that test (small values cast doubt on parallel trends).
        reference: Omitted relative period.
        n_obs: Observations used.
    """

    coefficients: pd.DataFrame
    pretrend_stat: float
    pretrend_p: float
    reference: int
    n_obs: int

    @property
    def pretrends_ok(self) -> bool:
        return not (self.pretrend_p < 0.05)


def _period_coordinates(
    times: np.ndarray, cohorts: np.ndarray, period_format: str
) -> dict[float, float]:
    """Map period labels internally while retaining the original values in results."""
    if period_format == "numeric":
        labels = [float(value) for value in (*times, *cohorts) if not np.isnan(value)]
        return {value: value for value in labels}
    if period_format != "yyyymm":
        raise ValueError("period_format must be 'numeric' or 'yyyymm'")
    if not np.isfinite(times).all():
        raise ValueError("time labels must be finite when period_format='yyyymm'")

    labels = [float(value) for value in (*times, *cohorts) if np.isfinite(value)]

    def month_ordinal(value: float) -> float:
        if not value.is_integer() or not 100000 <= value <= 999999:
            raise ValueError(
                "time and finite cohort labels must consistently use valid YYYYMM months"
            )
        year, month = divmod(int(value), 100)
        if not 1 <= month <= 12:
            raise ValueError(
                "time and finite cohort labels must consistently use valid YYYYMM months"
            )
        return float(year * 12 + month - 1)

    return {value: month_ordinal(value) for value in labels}


def event_study(
    df: pd.DataFrame,
    *,
    brief: ModelingBrief,
    cohort: str,
    outcome: str | None = None,
    unit: str | None = None,
    time: str | None = None,
    period_format: Literal["numeric", "yyyymm"] = "numeric",
    leads: int = 4,
    lags: int = 4,
    reference: int = -1,
    alpha: float = 0.05,
) -> EventStudyResult:
    """TWFE event study with binned endpoints.

    Args:
        df: Long panel.
        brief: Confirmed brief with ``method="event_study"``.
        cohort: Column with each unit's first treated period on the same scale as ``time``
            (NaN for never-treated units).
        outcome: Outcome column (defaults to the brief's).
        unit: Unit column (defaults to the brief's).
        time: Numeric period column (defaults to the brief's).
        period_format: ``"numeric"`` preserves numeric spacing; use ``"yyyymm"`` to treat
            valid six-digit year-month labels as calendar months for leads/lags.
        leads: Pre-periods estimated separately; earlier ones are binned into ``-leads``.
        lags: Post-periods estimated separately; later ones are binned into ``lags``.
        reference: Relative period normalised to zero.
        alpha: Significance level for intervals.
    """
    require_confirmed(brief, "event_study")
    if isinstance(leads, bool) or not isinstance(leads, (int, np.integer)) or leads < 1:
        raise ValueError("leads must be a positive integer")
    if isinstance(lags, bool) or not isinstance(lags, (int, np.integer)) or lags < 0:
        raise ValueError("lags must be a nonnegative integer")
    if isinstance(reference, bool) or not isinstance(reference, (int, np.integer)):
        raise ValueError("reference must be an integer")
    if not -leads <= reference <= lags:
        raise ValueError("reference must lie within the event-time window")

    y_col = _pick("outcome", outcome, brief.outcome if brief else None)
    u_col = _pick("unit", unit, brief.unit if brief else None)
    t_col = _pick("time", time, brief.time if brief else None)
    require_confirmed(brief, "event_study", df, [y_col, u_col, t_col, cohort])

    _validate_panel_keys(df, u_col, t_col)
    _validate_unit_constant(df, u_col, cohort, "treatment cohort")
    data = df[[y_col, u_col, t_col, cohort]].dropna(subset=[y_col, u_col, t_col]).copy()
    outcome_values = _finite_outcome_values(data, y_col)
    time_labels = data[t_col].to_numpy(float)
    cohort_labels = data[cohort].to_numpy(float)
    _validate_period_labels(time_labels, cohort_labels)
    coordinates = _period_coordinates(time_labels, cohort_labels, period_format)
    relative_time = np.array(
        [
            coordinates[time_label] - coordinates[cohort_label]
            if np.isfinite(cohort_label)
            else np.nan
            for time_label, cohort_label in zip(time_labels, cohort_labels, strict=True)
        ]
    )
    rel = pd.Series(relative_time, index=data.index).clip(-leads, lags)
    if not np.isfinite(cohort_labels).any():
        raise ValueError("at least one treated unit is required")
    if not ((rel.to_numpy() == reference) & np.isfinite(cohort_labels)).any():
        raise ValueError("reference period must include at least one treated observation")
    ks = [k for k in range(-leads, lags + 1) if k != reference]
    D = np.column_stack([((rel == k) & np.isfinite(cohort_labels)).to_numpy(float) for k in ks])
    keep = D.std(axis=0) > 0
    ks = [k for k, ok in zip(ks, keep, strict=True) if ok]
    D = D[:, keep]
    M = np.column_stack([outcome_values, D])
    Z = _demean_twoway(M, data[u_col].to_numpy(), data[t_col].to_numpy())
    n_t = data[t_col].nunique()
    beta, V, _, dof = _ols(Z[:, 1:], Z[:, 0], clusters=data[u_col].to_numpy(), absorbed=n_t - 1)
    se = np.sqrt(np.clip(np.diag(V), 0, None))
    crit = t_critical(1 - alpha, dof)
    coefs = pd.DataFrame(
        {
            "rel_time": ks,
            "estimate": beta,
            "se": se,
            "ci_low": beta - crit * se,
            "ci_high": beta + crit * se,
        }
    )
    ref_row = pd.DataFrame(
        {"rel_time": [reference], "estimate": [0.0], "se": [0.0], "ci_low": [0.0], "ci_high": [0.0]}
    )
    coefs = pd.concat([coefs, ref_row]).sort_values("rel_time").reset_index(drop=True)

    pre = [i for i, k in enumerate(ks) if k < reference]
    if pre:
        b = beta[pre]
        Vp = V[np.ix_(pre, pre)]
        stat = float(b @ np.linalg.pinv(Vp) @ b)
        p = _chi2_sf(stat, len(pre))
    else:
        stat, p = float("nan"), float("nan")
    return EventStudyResult(coefs, stat, p, reference, len(data))


# ---------------------------------------------------------------------------
# Staggered DiD (group-time ATT)
# ---------------------------------------------------------------------------


@dataclass
class StaggeredDiDResult:
    """Group-time average treatment effects and their aggregations.

    Attributes:
        group_time: Frame with ``cohort``, ``time``, ``att``, ``se``, ``n_cohort``, ``post``.
        overall: Size-weighted average of post-treatment ATT(g, t).
        dynamic: Frame with ``event_time``, ``att``, ``se`` aggregated across cohorts.
        control_group: ``never_treated`` or ``not_yet_treated``.
        n_boot: Bootstrap replicates used for standard errors.
    """

    group_time: pd.DataFrame
    overall: EstimateResult
    dynamic: pd.DataFrame
    control_group: str
    n_boot: int


def _cs_core(
    Y: np.ndarray,
    coh: np.ndarray,
    times: np.ndarray,
    control: str,
    anticipation: int,
    coordinates: dict[float, float] | None = None,
) -> dict[tuple[float, float], tuple[float, int]]:
    out: dict[tuple[float, float], tuple[float, int]] = {}
    pos = {t: i for i, t in enumerate(times)}
    coordinates = coordinates or {float(value): float(value) for value in times}
    label_by_coordinate = {coordinates[float(t)]: t for t in times}
    cohort_coordinates = np.array(
        [coordinates[float(g)] if np.isfinite(g) else float("inf") for g in coh]
    )
    for g in np.unique(coh[np.isfinite(coh)]):
        treated = coh == g
        n_g = int(treated.sum())
        if n_g == 0:
            continue
        cohort_coordinate = coordinates[float(g)]
        for t in times:
            time_coordinate = coordinates[float(t)]
            base_coordinate = (
                cohort_coordinate - 1 - anticipation
                if time_coordinate >= cohort_coordinate - anticipation
                else time_coordinate - 1
            )
            base = label_by_coordinate.get(base_coordinate)
            if base is None or t not in pos or base == t:
                continue
            if control == "never_treated":
                ctrl = ~np.isfinite(coh)
            else:
                ctrl = (~np.isfinite(coh)) | (
                    cohort_coordinates - anticipation > max(time_coordinate, base_coordinate)
                )
            ctrl &= ~treated
            if ctrl.sum() == 0:
                continue
            dy = Y[:, pos[t]] - Y[:, pos[base]]
            out[(float(g), float(t))] = (float(dy[treated].mean() - dy[ctrl].mean()), n_g)
    return out


def _cs_aggregate(
    gt: dict[tuple[float, float], tuple[float, int]],
    coordinates: dict[float, float] | None = None,
) -> tuple[float, dict[float, float]]:
    coordinate = coordinates or {}

    def coord(value: float) -> float:
        return coordinate.get(float(value), float(value))

    post = [(att, n) for (g, t), (att, n) in gt.items() if coord(t) >= coord(g)]
    overall = (sum(a * n for a, n in post) / sum(n for _, n in post)) if post else float("nan")
    by_e: dict[float, list[tuple[float, int]]] = {}
    for (g, t), (att, n) in gt.items():
        by_e.setdefault(coord(t) - coord(g), []).append((att, n))
    dyn = {e: sum(a * n for a, n in v) / sum(n for _, n in v) for e, v in by_e.items()}
    return overall, dyn


def staggered_did(
    df: pd.DataFrame,
    *,
    brief: ModelingBrief,
    cohort: str,
    outcome: str | None = None,
    unit: str | None = None,
    time: str | None = None,
    period_format: Literal["numeric", "yyyymm"] = "numeric",
    control_group: Literal["never_treated", "not_yet_treated"] = "never_treated",
    anticipation: int = 0,
    n_boot: int = 199,
    alpha: float = 0.05,
    seed: int | None = 0,
) -> StaggeredDiDResult:
    """Group-time ATT(g, t) for staggered adoption, no external library.

    For each cohort ``g`` (first treated period) and period ``t``, ATT(g, t) compares the
    change in the outcome from a base period to ``t`` for cohort ``g`` against the same change
    for the control group. Post-treatment cells use the last pre-treatment period ``g - 1`` as
    base; pre-treatment cells use ``t - 1`` (short differences), which gives placebo estimates
    that should hover around zero under parallel trends. Set ``period_format="yyyymm"`` for
    valid six-digit calendar-month labels; the original labels remain in the results.

    Only units observed in every period are used (balanced panel). Each unit-period must occur
    once and each unit must have one consistent cohort assignment; duplicates are rejected rather
    than averaged. Standard errors come from a unit-level nonparametric bootstrap.

    Args:
        df: Long panel.
        brief: Confirmed brief with ``method="staggered_did"``.
        cohort: First treated period per unit (NaN, 0 or inf for never-treated).
        outcome: Outcome column (defaults to the brief's).
        unit: Unit column (defaults to the brief's).
        time: Numeric period column (defaults to the brief's).
        period_format: ``"numeric"`` preserves numeric spacing; ``"yyyymm"`` uses calendar
            months for baseline selection and event-time aggregation.
        control_group: ``never_treated`` or ``not_yet_treated``.
        anticipation: Periods before ``g`` in which units may already react.
        n_boot: Bootstrap replicates (0 disables standard errors).
        alpha: Significance level.
        seed: Random seed for the bootstrap.
    """
    require_confirmed(brief, "staggered_did")
    y_col = _pick("outcome", outcome, brief.outcome if brief else None)
    u_col = _pick("unit", unit, brief.unit if brief else None)
    t_col = _pick("time", time, brief.time if brief else None)
    require_confirmed(brief, "staggered_did", df, [y_col, u_col, t_col, cohort])
    if (
        isinstance(anticipation, bool)
        or not isinstance(anticipation, (int, np.integer))
        or anticipation < 0
    ):
        raise ValueError("anticipation must be a nonnegative integer")
    if (
        isinstance(n_boot, bool)
        or not isinstance(n_boot, (int, np.integer))
        or (n_boot != 0 and n_boot < 2)
    ):
        raise ValueError("n_boot must be zero or an integer of at least two")
    if control_group not in ("never_treated", "not_yet_treated"):
        raise ValueError("control_group must be 'never_treated' or 'not_yet_treated'")

    _validate_panel_keys(df, u_col, t_col)
    _validate_unit_constant(df, u_col, cohort, "treatment cohort")

    _validate_period_labels(df[t_col].to_numpy(float), df[cohort].to_numpy(float))

    wide = df.pivot_table(index=u_col, columns=t_col, values=y_col, aggfunc="mean")
    wide = wide.dropna()
    times = np.asarray(wide.columns, float)
    coh_raw = df.groupby(u_col)[cohort].first().reindex(wide.index).astype(float)
    coh = coh_raw.replace(0, np.inf).fillna(np.inf).to_numpy()
    Y = wide.to_numpy(float)
    if not np.isfinite(Y).all():
        raise ValueError(f"outcome column '{y_col}' must contain only finite values")
    if not np.isfinite(coh).any():
        raise ValueError("no treated cohorts found")
    if control_group == "never_treated" and np.isfinite(coh).all():
        raise ValueError("no never-treated units; use control_group='not_yet_treated'")

    coordinates = _period_coordinates(times, coh, period_format)
    gt = _cs_core(Y, coh, times, control_group, anticipation, coordinates)
    overall, dyn = _cs_aggregate(gt, coordinates)

    rng = np.random.default_rng(seed)
    boot_gt: dict[tuple[float, float], list[float]] = {k: [] for k in gt}
    boot_overall: list[float] = []
    boot_dyn: dict[float, list[float]] = {e: [] for e in dyn}
    for _ in range(n_boot):
        idx = rng.integers(0, len(Y), len(Y))
        b = _cs_core(Y[idx], coh[idx], times, control_group, anticipation, coordinates)
        o, d = _cs_aggregate(b, coordinates)
        for k, (a, _n) in b.items():
            if k in boot_gt:
                boot_gt[k].append(a)
        if math.isfinite(o):
            boot_overall.append(o)
        for e, a in d.items():
            if e in boot_dyn:
                boot_dyn[e].append(a)

    def _sd(v: list[float]) -> float:
        return float(np.std(v, ddof=1)) if len(v) > 1 else float("nan")

    z = z_critical(1 - alpha)
    gt_df = pd.DataFrame(
        [
            {
                "cohort": g,
                "time": t,
                "att": a,
                "se": _sd(boot_gt[(g, t)]),
                "n_cohort": n,
                "post": coordinates[float(t)] >= coordinates[float(g)],
            }
            for (g, t), (a, n) in sorted(gt.items())
        ]
    )
    dyn_df = pd.DataFrame(
        [{"event_time": e, "att": a, "se": _sd(boot_dyn[e])} for e, a in sorted(dyn.items())]
    )
    if not dyn_df.empty:
        dyn_df["ci_low"] = dyn_df["att"] - z * dyn_df["se"]
        dyn_df["ci_high"] = dyn_df["att"] + z * dyn_df["se"]
    se_o = _sd(boot_overall)
    overall_res = _result(
        "staggered_did",
        overall,
        se_o,
        float("inf"),
        int(Y.size),
        alpha,
        n_units=len(Y),
        n_cohorts=int(np.unique(coh[np.isfinite(coh)]).size),
        control_group=control_group,
    )
    return StaggeredDiDResult(gt_df, overall_res, dyn_df, control_group, n_boot)


# ---------------------------------------------------------------------------
# Propensity-score matching
# ---------------------------------------------------------------------------


def _logit_fit(
    X: np.ndarray, d: np.ndarray, ridge: float = 1e-6, max_iter: int = 100
) -> np.ndarray:
    """Logistic regression by Newton-Raphson; returns coefficients (first is the intercept)."""
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Xs = np.column_stack([np.ones(len(X)), (X - mu) / sd])
    w = np.zeros(Xs.shape[1])
    for _ in range(max_iter):
        p = 1 / (1 + np.exp(-np.clip(Xs @ w, -30, 30)))
        grad = Xs.T @ (d - p) - ridge * w
        H = (Xs * (p * (1 - p))[:, None]).T @ Xs + ridge * np.eye(len(w))
        step = np.linalg.solve(H, grad)
        w += step
        if np.max(np.abs(step)) < 1e-8:
            break
    return np.concatenate([[w[0] - np.sum(w[1:] * mu / sd)], w[1:] / sd])


def _smd(a: np.ndarray, b: np.ndarray, wb: np.ndarray | None, pooled_sd: float) -> float:
    """Compute an SMD; report infinite imbalance when zero variance separates group means."""
    mb = np.average(b, weights=wb) if wb is not None else b.mean()
    difference = float(a.mean() - mb)
    if not math.isfinite(pooled_sd):
        return math.inf
    if pooled_sd == 0:
        return 0.0 if difference == 0 else math.copysign(math.inf, difference)
    return difference / pooled_sd


@dataclass
class PSMResult:
    """Propensity-score matching estimate of the ATT.

    Attributes:
        result: The ATT with standard error and interval.
        balance: Frame with ``covariate``, ``smd_before``, ``smd_after``.
        n_treated: Treated units in the data.
        n_matched: Treated units that found a match within the caliper.
        max_smd_after: Largest absolute post-match SMD; infinity marks zero-variance separation.
        balanced: True only when finite post-match SMDs are below ``0.1``.
    """

    result: EstimateResult
    balance: pd.DataFrame
    n_treated: int
    n_matched: int
    max_smd_after: float
    balanced: bool


def psm_att(
    df: pd.DataFrame,
    *,
    brief: ModelingBrief,
    outcome: str | None = None,
    treatment: str | None = None,
    covariates: Sequence[str] | None = None,
    k: int = 1,
    caliper: float | None = 0.2,
    alpha: float = 0.05,
) -> PSMResult:
    """Nearest-neighbour matching on the logit propensity score, with replacement.

    Args:
        df: One row per unit.
        brief: Confirmed brief with ``method="psm"``.
        outcome: Outcome column (defaults to the brief's).
        treatment: 0/1 treatment column (defaults to the brief's).
        covariates: Numeric covariates for the propensity model (defaults to the brief's).
        k: Controls matched to each treated unit.
        caliper: Maximum distance in standard deviations of the logit score (``None`` = no
            caliper). Treated units without a match inside the caliper are dropped.
        alpha: Significance level.

    The standard error treats matched sets as fixed (the paired-difference variance); it is
    conservative-to-slightly-optimistic depending on match reuse and is reported as an
    approximation.
    """
    require_confirmed(brief, "psm")
    y_col = _pick("outcome", outcome, brief.outcome if brief else None)
    d_col = _pick("treatment", treatment, brief.treatment if brief else None)
    covs = list(covariates if covariates is not None else (brief.covariates if brief else []))
    require_confirmed(brief, "psm", df, [y_col, d_col, *covs])
    if not covs:
        raise BriefMismatch("PSM needs at least one covariate")

    data = df[[y_col, d_col, *covs]].dropna()
    X = data[covs].to_numpy(float)
    d = data[d_col].to_numpy(float)
    _validate_binary_treatment(d)
    y = _finite_outcome_values(data, y_col)
    coef = _logit_fit(X, d)
    score = coef[0] + X @ coef[1:]
    t_idx = np.flatnonzero(d == 1)
    c_idx = np.flatnonzero(d == 0)
    width = caliper * score.std() if caliper is not None else np.inf

    c_scores = score[c_idx]
    order = np.argsort(c_scores)
    sorted_scores = c_scores[order]
    diffs, matched_t, weights = [], [], np.zeros(len(c_idx))
    kk = min(k, len(c_idx))
    for i in t_idx:
        pos = np.searchsorted(sorted_scores, score[i])
        lo, hi = max(0, pos - kk), min(len(sorted_scores), pos + kk)
        cand = order[lo:hi]
        dist = np.abs(c_scores[cand] - score[i])
        best = cand[np.argsort(dist)[:kk]]
        best = best[np.abs(c_scores[best] - score[i]) <= width]
        if len(best) == 0:
            continue
        diffs.append(y[i] - y[c_idx[best]].mean())
        matched_t.append(i)
        weights[best] += 1.0 / len(best)
    if not diffs:
        raise ValueError("no treated unit found a match inside the caliper")
    diffs_arr = np.asarray(diffs)
    att = float(diffs_arr.mean())
    se = (
        float(diffs_arr.std(ddof=1) / math.sqrt(len(diffs_arr)))
        if len(diffs_arr) > 1
        else float("nan")
    )

    rows = []
    mt = np.asarray(matched_t)
    for j, c in enumerate(covs):
        xt, xc = X[t_idx, j], X[c_idx, j]
        pooled = math.sqrt((xt.var(ddof=1) + xc.var(ddof=1)) / 2) if len(xt) > 1 else 0.0
        rows.append(
            {
                "covariate": c,
                "smd_before": _smd(xt, xc, None, pooled),
                "smd_after": _smd(X[mt, j], xc, weights if weights.sum() else None, pooled),
            }
        )
    balance = pd.DataFrame(rows)
    max_after = float(balance["smd_after"].abs().max())
    res = _result("psm_att", att, se, len(diffs_arr) - 1, len(data), alpha, caliper=caliper, k=k)
    return PSMResult(res, balance, len(t_idx), len(mt), max_after, max_after < 0.1)


# ---------------------------------------------------------------------------
# Instrumental variables
# ---------------------------------------------------------------------------


def iv_2sls(
    df: pd.DataFrame,
    *,
    brief: ModelingBrief,
    instruments: Sequence[str],
    outcome: str | None = None,
    treatment: str | None = None,
    exog: Sequence[str] | None = None,
    alpha: float = 0.05,
) -> EstimateResult:
    """Two-stage least squares with heteroskedasticity-robust (HC1) standard errors.

    ``details`` carries ``first_stage_f`` (classical F for the excluded instruments),
    ``first_stage_f_robust`` (HC1 Wald / q) and ``weak_instrument`` (F below 10).
    """
    require_confirmed(brief, "iv")
    y_col = _pick("outcome", outcome, brief.outcome if brief else None)
    d_col = _pick("treatment", treatment, brief.treatment if brief else None)
    ex = list(exog if exog is not None else (brief.covariates if brief else []))
    inst = list(instruments)
    require_confirmed(brief, "iv", df, [y_col, d_col, *ex, *inst])
    if not inst:
        raise BriefMismatch("IV needs at least one instrument")

    data = df[[y_col, d_col, *ex, *inst]].dropna()
    n = len(data)
    y = _finite_outcome_values(data, y_col)
    one = np.ones((n, 1))
    W = np.column_stack([one, data[ex].to_numpy(float)]) if ex else one
    Zi = data[inst].to_numpy(float)
    Z = np.column_stack([W, Zi])
    d = data[d_col].to_numpy(float)

    # First stage.
    pi, Vpi, u_full, _ = _ols(Z, d)
    _, _, u_restr, _ = _ols(W, d)
    q = Zi.shape[1]
    rss_u, rss_r = float(u_full @ u_full), float(u_restr @ u_restr)
    f_classic = ((rss_r - rss_u) / q) / (rss_u / max(n - Z.shape[1], 1)) if rss_u > 0 else np.inf
    b_inst = pi[-q:]
    V_inst = Vpi[-q:, -q:]
    f_robust = float(b_inst @ np.linalg.pinv(V_inst) @ b_inst) / q

    # Second stage.
    X = np.column_stack([W, d])
    Xhat = Z @ np.linalg.pinv(Z.T @ Z) @ Z.T @ X
    A = np.linalg.pinv(Xhat.T @ X)
    beta = A @ Xhat.T @ y
    u = y - X @ beta
    meat = (Xhat * (u**2)[:, None]).T @ Xhat
    bread = np.linalg.pinv(Xhat.T @ Xhat)
    k = X.shape[1]
    V = (n / max(n - k, 1)) * bread @ meat @ bread
    return _result(
        "iv_2sls",
        beta[-1],
        math.sqrt(max(V[-1, -1], 0.0)),
        n - k,
        n,
        alpha,
        first_stage_f=float(f_classic),
        first_stage_f_robust=f_robust,
        weak_instrument=bool(min(f_classic, f_robust) < 10),
        instruments=inst,
    )


# ---------------------------------------------------------------------------
# Double machine learning
# ---------------------------------------------------------------------------


def dml(
    df: pd.DataFrame,
    *,
    brief: ModelingBrief,
    outcome: str | None = None,
    treatment: str | None = None,
    covariates: Sequence[str] | None = None,
    n_folds: int = 5,
    backend: Literal["auto", "econml", "sklearn"] = "auto",
    learner: Literal["forest", "boosting", "linear"] = "forest",
    alpha: float = 0.05,
    seed: int = 0,
) -> EstimateResult:
    """Partially linear DML estimate of a constant treatment effect.

    ``backend="auto"`` uses econml's ``LinearDML`` when installed and otherwise a cross-fitted
    partialling-out estimator (Chernozhukov et al., 2018) on scikit-learn learners:
    residualise outcome and treatment on the covariates out of fold, then regress residual on
    residual. Requires scikit-learn in both cases.
    """
    require_confirmed(brief, "dml")
    y_col = _pick("outcome", outcome, brief.outcome if brief else None)
    d_col = _pick("treatment", treatment, brief.treatment if brief else None)
    covs = list(covariates if covariates is not None else (brief.covariates if brief else []))
    require_confirmed(brief, "dml", df, [y_col, d_col, *covs])
    if not covs:
        raise BriefMismatch("DML needs covariates")

    data = df[[y_col, d_col, *covs]].dropna()
    X = data[covs].to_numpy(float)
    d = data[d_col].to_numpy(float)
    y = _finite_outcome_values(data, y_col)
    n = len(data)

    ensemble = optional_import("sklearn.ensemble", "DML", "stats")
    linear = optional_import("sklearn.linear_model", "DML", "stats")
    model_sel = optional_import("sklearn.model_selection", "DML", "stats")

    def make() -> Any:
        if learner == "forest":
            return ensemble.RandomForestRegressor(
                n_estimators=200, min_samples_leaf=5, random_state=seed, n_jobs=-1
            )
        if learner == "boosting":
            return ensemble.GradientBoostingRegressor(random_state=seed)
        if learner == "linear":
            return linear.LinearRegression()
        raise ValueError("learner must be 'forest', 'boosting' or 'linear'")

    use_econml = backend == "econml" or (backend == "auto" and has_module("econml"))
    if use_econml:
        dml_mod = optional_import("econml.dml", "DML with the econml backend", "stats")
        est = dml_mod.LinearDML(model_y=make(), model_t=make(), cv=n_folds, random_state=seed)
        est.fit(y, d, X=None, W=X)
        point = float(np.ravel(est.ate())[0])
        lo, hi = (float(np.ravel(v)[0]) for v in est.ate_interval(alpha=alpha))
        se = (hi - lo) / (2 * z_critical(1 - alpha))
        return _result(
            "dml_econml", point, se, float("inf"), n, alpha, n_folds=n_folds, learner=learner
        )

    folds = model_sel.KFold(n_splits=n_folds, shuffle=True, random_state=seed)
    ry, rd = np.empty(n), np.empty(n)
    for train, test in folds.split(X):
        ry[test] = y[test] - make().fit(X[train], y[train]).predict(X[test])
        rd[test] = d[test] - make().fit(X[train], d[train]).predict(X[test])
    denom = float(np.mean(rd**2))
    if denom == 0:
        raise ValueError("treatment is fully explained by covariates; effect not identified")
    theta = float(np.mean(ry * rd) / denom)
    psi = (ry - theta * rd) * rd
    se = math.sqrt(float(np.mean(psi**2)) / denom**2 / n)
    return _result(
        "dml_partialling_out", theta, se, float("inf"), n, alpha, n_folds=n_folds, learner=learner
    )


# ---------------------------------------------------------------------------
# Sensitivity analysis
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RobustnessValue:
    """Sensitivity of a regression estimate to an unobserved confounder.

    Attributes:
        partial_r2: Partial R-squared of the treatment with the outcome.
        rv: Strength (partial R-squared with both treatment and outcome) a confounder needs to
            bring the estimate to ``(1 - q)`` times its value.
        rv_alpha: Strength needed to make the estimate no longer significant at ``alpha``.
        q: Fraction of the estimate to explain away (1 = all of it).
    """

    partial_r2: float
    rv: float
    rv_alpha: float
    q: float

    def interpretation(self) -> str:
        return (
            f"An unobserved confounder explaining {self.rv:.1%} of the residual variance "
            f"of both treatment and outcome would reduce the estimate by {self.q:.0%}; "
            f"one explaining {self.rv_alpha:.1%} would make it insignificant."
        )


def robustness_value(
    estimate: float, se: float, dof: float, q: float = 1.0, alpha: float = 0.05
) -> RobustnessValue:
    """Robustness value of Cinelli and Hazlett (2020), section 4.

    With ``t = estimate / se``, partial Cohen's ``f = |t| / sqrt(dof)`` and ``f_q = q f``:

    * ``RV_q = (sqrt(f_q^4 + 4 f_q^2) - f_q^2) / 2``.
    * ``RV_{q,alpha}`` uses ``f_q - f*`` in the same formula, where
      ``f* = t*_{alpha, dof-1} / sqrt(dof - 1)``; it is 0 when ``f_q <= f*`` (the reduced
      estimate is already not significant). When ``f_q > 1 / f*`` the confounder that
      minimises the needed strength explains *all* residual outcome variance, and the paper's
      extreme-scenario bound applies instead: ``RV_{q,alpha} = (f_q^2 - f*^2) / (1 + f_q^2)``.
    """
    if not math.isfinite(estimate):
        raise ValueError("estimate must be finite")
    if not (se > 0 and math.isfinite(se)):
        raise ValueError("need a finite se > 0")
    if not (math.isfinite(dof) and dof > 1):
        raise ValueError("need a finite dof > 1")
    if not (math.isfinite(q) and 0 <= q <= 1):
        raise ValueError("q must be finite and between 0 and 1")
    if not (math.isfinite(alpha) and 0 < alpha < 1):
        raise ValueError("alpha must be finite and between 0 and 1")
    t = estimate / se
    fq = q * abs(t) / math.sqrt(dof)

    def rv_of(x: float) -> float:
        if x <= 0:
            return 0.0
        return 0.5 * (math.sqrt(x**4 + 4 * x**2) - x**2)

    f_crit = t_critical(1 - alpha, dof - 1) / math.sqrt(dof - 1)
    if fq > 1 / f_crit:
        rv_alpha = max(0.0, (fq**2 - f_crit**2) / (1 + fq**2))
    else:
        rv_alpha = rv_of(fq - f_crit)
    return RobustnessValue(
        partial_r2=t * t / (t * t + dof),
        rv=rv_of(fq),
        rv_alpha=rv_alpha,
        q=q,
    )


def e_value(rr: float, ci_limit: float | None = None) -> dict[str, float]:
    """E-value (VanderWeele and Ding, 2017) for a risk ratio and optionally its CI limit.

    The E-value is the minimum risk-ratio association an unmeasured confounder would need with
    both treatment and outcome to explain away the observed association. Ratios below 1 are
    inverted first. For the CI limit nearest to 1, the E-value is 1 if the interval covers 1.
    """

    def ev(x: float) -> float:
        if not (math.isfinite(x) and x > 0):
            raise ValueError("risk ratios must be finite and positive")
        x = 1 / x if x < 1 else x
        return x + math.sqrt(x * (x - 1))

    out = {"rr": rr, "e_value": ev(rr)}
    if ci_limit is not None:
        if not (math.isfinite(ci_limit) and ci_limit > 0):
            raise ValueError("confidence limits must be finite and positive")
        covers = (rr >= 1 and ci_limit <= 1) or (rr < 1 and ci_limit >= 1)
        out["e_value_ci"] = 1.0 if covers else ev(ci_limit)
    return out


def e_value_from_smd(d: float, se: float | None = None) -> dict[str, float]:
    """E-value for a standardized mean difference using ``RR ~= exp(0.91 d)``."""
    if not math.isfinite(d):
        raise ValueError("standardized mean difference must be finite")
    if se is not None and not (math.isfinite(se) and se > 0):
        raise ValueError("standard error must be finite and positive")
    rr = math.exp(0.91 * d)
    lim = None
    if se is not None:
        z = z_critical(0.95)
        lim = math.exp(0.91 * (d - z * se)) if d >= 0 else math.exp(0.91 * (d + z * se))
    return e_value(rr, lim)


__all__ = [
    "METHODS",
    "BriefMismatch",
    "BriefNotConfirmed",
    "EstimateResult",
    "EventStudyResult",
    "ModelingBrief",
    "PSMResult",
    "RobustnessValue",
    "StaggeredDiDResult",
    "did_twfe",
    "dml",
    "e_value",
    "e_value_from_smd",
    "event_study",
    "iv_2sls",
    "psm_att",
    "require_confirmed",
    "robustness_value",
    "staggered_did",
]
