---
id: data-freshness-policy
title: When data is complete enough to report
type: analytical
last_verified: 2026-11-24
related: [survey-program, survey_coverage_daily, operating-calendar, survey-gap-2025-12]
---

## Rule

Report a period only once its data is complete, and say when it is not.

| Source | Refresh | Complete for a period after | Smallest reportable grain |
|---|---|---|---|
| `contacts` | daily | the next day's load | day (week for decisions) |
| `surveys` | daily | three days after period end (response lag) | month for segments, week for the total |
| `agents`, `customers` | weekly / daily snapshot | always current; no history | n/a |

## Why

Survey responses arrive up to three days after the contact. A CSAT for "this week" pulled on
Monday morning is missing most of Friday's and the weekend's responses, which skews it
towards contacts that respond fastest. Separately, pipelines fail silently: the
2025-12-01 to 2025-12-03 survey gap left about a third of that week's responses missing
and looked like an ordinary dip.

## How to apply

- Before any survey metric: run `survey_coverage_daily` over the window. Any day under half
  its usual responses gets a caveat; a zero day gets a data-incident check.
- Partial periods are labelled "partial (data through YYYY-MM-DD)".
- Snapshot tables (`agents`, `customers`) describe today. Say so when slicing history by team,
  vendor or plan.
