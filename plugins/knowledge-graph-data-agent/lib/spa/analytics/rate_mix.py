"""Shift-share (rate vs mix) decomposition of a change in a ratio metric.

A blended ratio metric over slices ``i`` of one dimension is ``R = sum_i w_i * r_i`` where
``w_i`` is slice ``i``'s share of the denominator and ``r_i`` is the slice's own rate. Between
a base period (0) and a comparison period (1) the change splits exactly into:

* **rate effect** -- slices themselves got better or worse at a fixed mix;
* **mix effect** -- volume moved between slices with different rates.

Two weightings are offered. Both are exactly additive (``rate + mix == R1 - R0`` to floating
point precision), both per slice and in total:

``midpoint`` (default, symmetric)::

    rate_i = (r1_i - r0_i) * (w0_i + w1_i) / 2
    mix_i  = (w1_i - w0_i) * ((r0_i + r1_i) / 2 - (R0 + R1) / 2)

``base`` (Laspeyres-style, rates held at the base period for the mix term)::

    rate_i = w1_i * (r1_i - r0_i)
    mix_i  = (w1_i - w0_i) * (r0_i - R0)

The mix term is centred on the blended rate. Because ``sum_i (w1_i - w0_i) == 0`` the centring
does not change the total, but it makes each slice readable on its own: moving volume into an
average slice contributes nothing. A slice present in only one period borrows its rate from the
other period, so it contributes pure mix and the identity stays exact.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd

Method = Literal["midpoint", "base"]

SLICE_COLUMNS = [
    "slice",
    "num0",
    "den0",
    "num1",
    "den1",
    "w0",
    "w1",
    "r0",
    "r1",
    "rate_effect",
    "mix_effect",
    "total_effect",
    "share_of_change",
]


@dataclass
class RateMixResult:
    """Outcome of a rate/mix decomposition.

    Attributes:
        dimension: Name of the dimension that was decomposed.
        base_rate: Blended rate in the base period.
        comparison_rate: Blended rate in the comparison period.
        change: ``comparison_rate - base_rate``.
        rate_effect: Sum of per-slice rate effects.
        mix_effect: Sum of per-slice mix effects.
        slices: One row per slice with weights, rates, effects and ``share_of_change``.
        method: Weighting used (``midpoint`` or ``base``).
    """

    dimension: str
    base_rate: float
    comparison_rate: float
    change: float
    rate_effect: float
    mix_effect: float
    slices: pd.DataFrame = field(repr=False)
    method: Method = "midpoint"

    @property
    def rate_share(self) -> float:
        """Fraction of the change attributable to rate (NaN when the change is zero)."""
        return self.rate_effect / self.change if self.change else float("nan")

    @property
    def mix_share(self) -> float:
        """Fraction of the change attributable to mix (NaN when the change is zero)."""
        return self.mix_effect / self.change if self.change else float("nan")

    @property
    def dominant_driver(self) -> str:
        """``"rate"``, ``"mix"`` or ``"none"`` by absolute size of the two effects."""
        if self.rate_effect == 0 and self.mix_effect == 0:
            return "none"
        return "rate" if abs(self.rate_effect) >= abs(self.mix_effect) else "mix"

    @property
    def residual(self) -> float:
        """Additivity check: ``change - (rate_effect + mix_effect)``; zero up to rounding."""
        return self.change - (self.rate_effect + self.mix_effect)

    def top_contributors(self, n: int = 5) -> pd.DataFrame:
        """The ``n`` slices with the largest absolute total effect."""
        order = self.slices["total_effect"].abs().sort_values(ascending=False).index
        return self.slices.loc[order].head(n).reset_index(drop=True)

    def summary(self) -> dict[str, float | str]:
        """Flat dictionary suitable for reports and judges."""
        return {
            "dimension": self.dimension,
            "method": self.method,
            "base_rate": self.base_rate,
            "comparison_rate": self.comparison_rate,
            "change": self.change,
            "rate_effect": self.rate_effect,
            "mix_effect": self.mix_effect,
            "rate_share": self.rate_share,
            "mix_share": self.mix_share,
            "dominant_driver": self.dominant_driver,
        }


def _aggregate(frame: pd.DataFrame, slice_col: str, num: str, den: str) -> pd.DataFrame:
    missing = {slice_col, num, den} - set(frame.columns)
    if missing:
        raise KeyError(f"rate/mix input is missing columns: {sorted(missing)}")
    if len({slice_col, num, den}) != 3:
        raise ValueError("slice, numerator and denominator columns must be distinct")

    values = frame[[slice_col, num, den]].copy()
    try:
        values[num] = pd.to_numeric(values[num], errors="raise").astype(float)
        values[den] = pd.to_numeric(values[den], errors="raise").astype(float)
    except (TypeError, ValueError):
        raise ValueError("numerators and denominators must be numeric") from None
    counts = values[[num, den]].to_numpy(dtype=float)
    if not np.isfinite(counts).all():
        raise ValueError("numerators and denominators must be present and finite")
    if (values[den] < 0).any():
        raise ValueError("denominators must be non-negative")
    if ((values[den] == 0) & (values[num] != 0)).any():
        raise ValueError("numerators must be zero when denominators are zero")

    out = values.groupby(slice_col, dropna=False)[[num, den]].sum().astype(float)
    if not np.isfinite(out[[num, den]].to_numpy(dtype=float)).all():
        raise ValueError("aggregated numerators and denominators must be finite")
    return out.rename(columns={num: "num", den: "den"})


def decompose_frames(
    base: pd.DataFrame,
    comparison: pd.DataFrame,
    slice_col: str = "slice",
    numerator: str = "numerator",
    denominator: str = "denominator",
    method: Method = "midpoint",
) -> RateMixResult:
    """Decompose the change in ``sum(numerator) / sum(denominator)`` between two frames.

    Each frame holds one or more rows per slice; rows are summed per slice first.

    Args:
        base: Base-period rows.
        comparison: Comparison-period rows.
        slice_col: Column naming the slice (dimension value).
        numerator: Numerator column (for example resolved contacts).
        denominator: Denominator column (for example all contacts).
        method: ``"midpoint"`` (symmetric) or ``"base"`` weighting.

    Returns:
        A :class:`RateMixResult`.

    Raises:
        ValueError: If either period has a zero total denominator, input counts are invalid,
            or ``method`` is unknown.
    """
    if method not in ("midpoint", "base"):
        raise ValueError(f"unknown method {method!r}; use 'midpoint' or 'base'")
    b = _aggregate(base, slice_col, numerator, denominator)
    c = _aggregate(comparison, slice_col, numerator, denominator)
    idx = b.index.union(c.index)
    b = b.reindex(idx, fill_value=0.0)
    c = c.reindex(idx, fill_value=0.0)
    d0, d1 = b["den"].sum(), c["den"].sum()
    if d0 <= 0 or d1 <= 0:
        raise ValueError("each period needs a positive total denominator")

    w0 = b["den"] / d0
    w1 = c["den"] / d1
    r0 = (b["num"] / b["den"]).where(b["den"] > 0)
    r1 = (c["num"] / c["den"]).where(c["den"] > 0)
    r0, r1 = r0.fillna(r1), r1.fillna(r0)
    r0, r1 = r0.fillna(0.0), r1.fillna(0.0)

    R0 = float(b["num"].sum() / d0)
    R1 = float(c["num"].sum() / d1)
    if method == "midpoint":
        rate = (r1 - r0) * (w0 + w1) / 2.0
        mix = (w1 - w0) * ((r0 + r1) / 2.0 - (R0 + R1) / 2.0)
    else:
        rate = w1 * (r1 - r0)
        mix = (w1 - w0) * (r0 - R0)
    total = rate + mix
    change = R1 - R0
    share = total / change if change else pd.Series(np.nan, index=idx)

    slices = pd.DataFrame(
        {
            "slice": idx,
            "num0": b["num"].to_numpy(),
            "den0": b["den"].to_numpy(),
            "num1": c["num"].to_numpy(),
            "den1": c["den"].to_numpy(),
            "w0": w0.to_numpy(),
            "w1": w1.to_numpy(),
            "r0": r0.to_numpy(),
            "r1": r1.to_numpy(),
            "rate_effect": rate.to_numpy(),
            "mix_effect": mix.to_numpy(),
            "total_effect": total.to_numpy(),
            "share_of_change": np.asarray(share, float),
        },
        columns=SLICE_COLUMNS,
    )
    return RateMixResult(
        dimension=slice_col,
        base_rate=R0,
        comparison_rate=R1,
        change=change,
        rate_effect=float(rate.sum()),
        mix_effect=float(mix.sum()),
        slices=slices,
        method=method,
    )


def decompose(
    df: pd.DataFrame,
    dimension: str,
    numerator: str,
    denominator: str,
    period_col: str,
    base_period: object,
    comparison_period: object,
    method: Method = "midpoint",
) -> RateMixResult:
    """Decompose a long-format frame with a period column.

    Args:
        df: Rows with ``period_col``, ``dimension``, ``numerator`` and ``denominator``.
        dimension: Column to decompose across.
        numerator: Numerator column.
        denominator: Denominator column.
        period_col: Column identifying the period of each row.
        base_period: Value of ``period_col`` for the base period.
        comparison_period: Value of ``period_col`` for the comparison period.
        method: ``"midpoint"`` or ``"base"``.
    """
    base = df[df[period_col] == base_period]
    comp = df[df[period_col] == comparison_period]
    if base.empty or comp.empty:
        raise ValueError(f"no rows for period {base_period!r} or {comparison_period!r}")
    res = decompose_frames(base, comp, dimension, numerator, denominator, method)
    return res


def decompose_rows(
    df: pd.DataFrame,
    dimension: str,
    outcome: str,
    period_col: str,
    base_period: object,
    comparison_period: object,
    method: Method = "midpoint",
) -> RateMixResult:
    """Decompose a unit-level frame where ``outcome`` is 0/1 (or numeric) per row.

    Each row contributes ``outcome`` to the numerator and 1 to the denominator, so the metric
    is the mean of ``outcome`` (for example a first-contact-resolution flag).
    """
    work = df[[dimension, period_col]].copy()
    work["_num"] = df[outcome].astype(float)
    work["_den"] = 1.0
    return decompose(
        work, dimension, "_num", "_den", period_col, base_period, comparison_period, method
    )


def contribution_shares(result: RateMixResult) -> pd.DataFrame:
    """Per-slice shares of the change, signed and absolute.

    ``signed_share`` sums to 1 (it is ``total_effect / change``); ``abs_share`` is each slice's
    fraction of the total absolute movement and also sums to 1, which is easier to read when
    slices pull in opposite directions.
    """
    s = result.slices[["slice", "rate_effect", "mix_effect", "total_effect"]].copy()
    s["signed_share"] = result.slices["share_of_change"]
    absolute = s["total_effect"].abs()
    s["abs_share"] = absolute / absolute.sum() if absolute.sum() else 0.0
    return s.sort_values("abs_share", ascending=False).reset_index(drop=True)


__all__ = [
    "RateMixResult",
    "contribution_shares",
    "decompose",
    "decompose_frames",
    "decompose_rows",
]
