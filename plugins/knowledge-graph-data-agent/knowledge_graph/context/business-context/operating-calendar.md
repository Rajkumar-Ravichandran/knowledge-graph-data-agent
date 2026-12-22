---
id: operating-calendar
title: Fiscal calendar, weeks and seasonality
type: business-context
last_verified: 2026-11-24
related: [contact_volume, data-freshness-policy, monthly-business-review]
---

## Context

- **Fiscal year = calendar year.** FY2025 runs 2025-01-01 to 2025-12-31.
- **Weeks start on Sunday and end on Saturday.** Generated SQL uses
  `spa.periods.period_trunc_sql` so DuckDB week buckets match that calendar. Weekly reviews
  use complete Sunday-to-Saturday weeks only. Code reads this from one place, `spa.periods`
  (used by `spa.analytics.data_utils`, `spa.voc.trending` and the SQL builder's `--grain`).
- **Weekly shape.** Saturday and Sunday run at about 55% of weekday volume.
- **Seasonality.** A gentle annual cycle of about plus or minus 10%, peaking in spring and
  lowest in autumn.
- **Known events.** The login outage in the week of 2025-10-06, the partner_b chat staffing
  change in 2025-08-04 to 2025-08-17, and the survey ingestion gap on 2025-12-01 to
  2025-12-03.

## Why it matters for analysis

- A partial week compared with a full week looks like a volume drop.
- Month-over-month volume comparisons must adjust for the number of weekend days.
- Year-over-year is not possible in the demo warehouse: it holds 2025 only (plus survey
  responses that land in early January 2026).

## Source

`src-generator`, `src-finance-calendar`.
