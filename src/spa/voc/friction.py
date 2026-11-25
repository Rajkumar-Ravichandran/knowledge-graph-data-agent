"""Friction-point monitoring: which specific customer problems are growing or hurting most.

A friction point is a fine-grained reason for contact within a topic (``double_charge``
within ``billing``). For each one the monitor compares a recent window with a longer
baseline window on a per-day basis and reports volume lift, a Poisson z-score, and outcome
quality (unresolved and transferred shares). Statuses:

* ``emerging`` -- little or no baseline volume, now material;
* ``elevated`` -- significantly above baseline;
* ``declining`` -- significantly below baseline;
* ``stable`` -- otherwise.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

import pandas as pd

from spa.voc.search import tokenize

STATUSES = ("emerging", "elevated", "declining", "stable")


@dataclass(frozen=True)
class FrictionStatus:
    """Monitoring summary for one friction point."""

    friction_point: str
    topic: str
    status: str
    recent_count: int
    baseline_count: int
    recent_per_day: float
    baseline_per_day: float
    lift: float
    z: float
    unresolved_share: float
    transferred_share: float
    key_phrases: tuple[str, ...]
    example_contact_ids: tuple[object, ...]

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.friction_point.lower()).strip("-")


def key_phrases(texts: pd.Series, n: int = 5) -> tuple[str, ...]:
    """Most frequent bigrams in the customer's opening line (falling back to unigrams) in ``texts``."""
    counts: Counter[str] = Counter()
    for t in texts:
        first = next(
            (
                line.split(":", 1)[1]
                for line in str(t).splitlines()
                if line.lower().startswith("customer:")
            ),
            str(t),
        )
        counts.update(set(tokenize(first, stem=False)))
    bigrams = [w for w, _ in counts.most_common() if "_" in w][:n]
    if len(bigrams) < n:
        bigrams += [w for w, _ in counts.most_common() if "_" not in w][: n - len(bigrams)]
    return tuple(b.replace("_", " ") for b in bigrams)


def monitor_friction(
    df: pd.DataFrame,
    as_of: date | str | pd.Timestamp | None = None,
    recent_days: int = 14,
    baseline_days: int = 56,
    label_column: str = "friction_point",
    z_threshold: float = 3.0,
    min_recent: int = 10,
) -> list[FrictionStatus]:
    """Classify every friction point in ``df`` (see module docstring).

    Args:
        df: Transcripts with ``contact_date``, ``topic``, ``label_column`` and optionally
            ``resolved`` / ``transferred`` / ``transcript``.
        as_of: Last day of the recent window (default: latest date in ``df``).
        recent_days: Recent window length.
        baseline_days: Baseline window length immediately before the recent window.
        label_column: Column holding the friction-point label.
        z_threshold: Poisson z beyond which a change is significant.
        min_recent: Minimum recent count for ``emerging`` / ``elevated``.

    Returns:
        Statuses sorted with emerging and elevated first, then by z descending.
    """
    if label_column not in df.columns:
        raise KeyError(f"column {label_column!r} not found; label transcripts first")
    d = pd.to_datetime(df["contact_date"]).dt.normalize()
    end = pd.Timestamp(as_of).normalize() if as_of is not None else d.max()
    r_start = end - pd.Timedelta(days=recent_days - 1)
    b_end = r_start - pd.Timedelta(days=1)
    b_start = b_end - pd.Timedelta(days=baseline_days - 1)
    recent = df[(d >= r_start) & (d <= end)]
    baseline = df[(d >= b_start) & (d <= b_end)]

    out = []
    for fp, grp in df.groupby(label_column):
        rec = recent[recent[label_column] == fp]
        bas = baseline[baseline[label_column] == fp]
        rc, bc = len(rec), len(bas)
        r_rate, b_rate = rc / recent_days, bc / baseline_days
        expected = b_rate * recent_days
        z = (rc - expected) / math.sqrt(max(expected, 1.0))
        lift = (r_rate / b_rate) if b_rate else (math.inf if rc else float("nan"))
        if bc <= max(2, baseline_days // 28) and rc >= min_recent:
            status = "emerging"
        elif z >= z_threshold and rc >= min_recent:
            status = "elevated"
        elif z <= -z_threshold:
            status = "declining"
        else:
            status = "stable"
        unresolved = (
            float((~rec["resolved"].astype(bool)).mean())
            if rc and "resolved" in rec
            else float("nan")
        )
        transferred = (
            float(rec["transferred"].astype(bool).mean())
            if rc and "transferred" in rec
            else float("nan")
        )
        sample = rec if rc else grp
        phrases = key_phrases(sample["transcript"]) if "transcript" in sample else ()
        out.append(
            FrictionStatus(
                friction_point=str(fp),
                topic=str(grp["topic"].mode().iat[0]) if "topic" in grp else "",
                status=status,
                recent_count=rc,
                baseline_count=bc,
                recent_per_day=r_rate,
                baseline_per_day=b_rate,
                lift=lift,
                z=z,
                unresolved_share=unresolved,
                transferred_share=transferred,
                key_phrases=phrases,
                example_contact_ids=tuple(sample["contact_id"].head(3).tolist())
                if "contact_id" in sample
                else (),
            )
        )
    order = {s: i for i, s in enumerate(STATUSES)}
    out.sort(key=lambda s: (order[s.status], -s.z))
    return out


def statuses_to_frame(statuses: list[FrictionStatus]) -> pd.DataFrame:
    """Monitoring output as a DataFrame."""
    return pd.DataFrame(
        [
            {
                "friction_point": s.friction_point,
                "topic": s.topic,
                "status": s.status,
                "recent": s.recent_count,
                "baseline": s.baseline_count,
                "lift": round(s.lift, 2) if math.isfinite(s.lift) else s.lift,
                "z": round(s.z, 2),
                "unresolved_share": round(s.unresolved_share, 3),
                "transferred_share": round(s.transferred_share, 3),
                "key_phrases": "; ".join(s.key_phrases),
            }
            for s in statuses
        ]
    )


__all__ = ["STATUSES", "FrictionStatus", "key_phrases", "monitor_friction", "statuses_to_frame"]
