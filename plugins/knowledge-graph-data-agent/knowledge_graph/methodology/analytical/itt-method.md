---
id: itt-method
title: Intention to target (ITT) and status bands
type: analytical
last_verified: 2026-11-24
related: [monthly-business-review, acronym-collisions, fcr_rate, aht_minutes, nps, contact_volume]
---

## Rule

Scorecards express each metric against its target as an intention-to-target index (ITT),
where 100 means exactly on target and above 100 always means better, whatever the metric's
direction. Targets and the band thresholds come from `TARGETS.md` only;
`spa.analytics.business_review` reads the same file.

## Why

A single scale lets a reader compare a rate where higher is better (FCR) with a duration where
lower is better (AHT) without remembering each direction. It also stops "FCR is 71%" being
read as good or bad without the target next to it.

## How to apply

| Metric direction | ITT | Example (FY2025 actual against FY2025 target) |
|---|---|---|
| `higher_better` | 100 x actual / target | FCR 70.6% against 72.0% gives ITT 98.1 (amber) |
| `lower_better` | 100 x target / actual | AHT 8.46 against 8.6 gives ITT 101.7 (green) |
| `higher_better` with a negative target (NPS) | 100 + (actual - target) | NPS -10.5 against -8 gives ITT 97.5 (amber) |
| `neutral` (volume) | no ITT; variance to plan in % | 77,310 against 78,000 is -0.9% |

Bands (thresholds in `TARGETS.md`): **green** (`on_track`) at 100 or more, **amber**
(`at_risk`) from 95 to under 100, **red** (`off_track`) below 95. Volume is flagged when it is
more than 10% away from plan in either direction, because both over- and under-forecast cost
money.

- The ratio formula breaks when the target is negative or zero: -10.5 / -8 gives 131,
  "green", for a miss. NPS therefore uses the point-difference form above.
- Compute ITT on the period's actual, never as an average of weekly ITTs.
- Volume plans in `TARGETS.md` are monthly. For a shorter window, prorate by day: each day
  carries its month's plan divided by the days in that month, so a week is about 7/30 of a
  month and a week spanning two months takes a share of each
  (`business_review.count_target_for_window`). Rate, duration and score targets apply to any
  window unchanged.
- ITT here never means intent-to-treat; see `acronym-collisions`.
