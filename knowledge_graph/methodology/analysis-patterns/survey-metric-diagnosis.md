---
id: survey-metric-diagnosis
title: Diagnosing a CSAT or NPS move
type: analysis-pattern
last_verified: 2026-11-24
related: [survey_coverage_daily, csat_by_resolution_outcome, survey-program, data-freshness-policy, csat-tracks-fcr, survey-gap-2025-12]
analyzes: [csat_rate, nps]
---

## When to use

CSAT or NPS moved and someone asks why. Tier 3.

## Steps

1. **Coverage first.** Run `survey_coverage_daily` over both periods. Missing days or a
   collapse in responses means a pipeline problem: stop, check `log/data-incidents/`, and
   report the move as unreliable.
2. **Completeness.** If the current period ended less than three days ago, it is partial
   (`data-freshness-policy`).
3. **Significance.** Two-proportion test on top-two-box counts; NPS needs at least 50
   responses per period.
4. **Through FCR.** Run `csat_by_resolution_outcome` for both periods. If the resolved and
   unresolved CSAT levels are unchanged and the resolved share moved, the cause is FCR:
   continue with `rca-rate-mix` on FCR.
5. **Otherwise localise** by vendor, channel and topic as for any rate metric.

## Output

Lead with whether the move is real and complete, then the FCR link, then any residual
driver.

## Pitfalls

- Treating the week of 2025-12-01 as a real CSAT move: it has about a third fewer
  responses than normal (`survey-gap-2025-12`).
- Comparing CSAT dated by response with FCR dated by contact without saying so.
