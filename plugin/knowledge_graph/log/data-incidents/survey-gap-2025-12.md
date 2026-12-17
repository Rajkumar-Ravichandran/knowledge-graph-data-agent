---
id: survey-gap-2025-12
title: Survey ingestion gap, 2025-12-01 to 2025-12-03
type: data-incident
last_verified: 2026-11-24
related: [surveys, csat_rate, nps, survey_coverage_daily, data-freshness-policy, survey-metric-diagnosis]
affects_metrics: [csat_rate, nps]
start: 2025-12-01
end: 2025-12-03
status: resolved
---

## Impact

No survey responses were ingested for three days: `surveys` has zero rows with a
`response_date` from 2025-12-01 to 2025-12-03. The week of 2025-12-01 has about 155
responses against about 235 in the weeks either side, so CSAT and NPS for that week, and for
December 2025, rest on fewer responses than usual. The responses were lost, not delayed, so
the remaining days are not biased by topic or channel.

## Detection

`survey_coverage_daily` over the window: three consecutive zero days, against 30 to 45
responses on a normal day.

## Workaround

Flag the week of 2025-12-01 as partial in survey trend lines, or exclude it. Monthly
December figures may be reported with a caveat. The rows were not backfilled.

## Source

- `src-generator` — planted data gaps and synthetic incident records.
- `src-profiling` — observed incident counts and date windows.
