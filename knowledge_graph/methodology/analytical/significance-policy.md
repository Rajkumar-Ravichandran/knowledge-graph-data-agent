---
id: significance-policy
title: When a metric move counts as real
type: analytical
last_verified: 2026-11-24
related: [rca-rate-mix, output-format-spec]
---

## Rules

- **Rates** (FCR, transfer, CSAT): a two-proportion z-test between the periods, with p < 0.05
  and at least the metric's `min_volume` in both periods.
- **Means** (AHT): a Welch t-test on per-day means, or compare the move with the standard
  deviation of the prior eight weeks.
- **Volume:** compare the week with the mean and standard deviation of the prior eight
  weeks; beyond 3 standard deviations is a spike.
- Report the test, the p-value or z-score, and both volumes. Below minimum volume, say
  "insufficient volume" instead of a direction.
