---
id: survey_coverage_daily
title: Daily survey responses and CSAT, to spot ingestion gaps
type: sql-pattern
last_verified: 2026-11-24
related: [csat_rate, nps, surveys, survey-gap-2025-12, data-freshness-policy]
queries_tables: [surveys]
computes_metrics: [csat_rate]
---

## When to use

Before explaining any CSAT or NPS move. A day with zero or very few responses is a pipeline
problem, not a customer one. Run it over the window you are about to report.

## SQL

```sql
WITH days AS (
  SELECT CAST(d AS DATE) AS response_date
  FROM generate_series(DATE '2025-11-24', DATE '2025-12-07', INTERVAL 1 DAY) AS g(d)
),
daily AS (
  SELECT
    s.response_date,
    COUNT(*) AS responses,
    SUM(CASE WHEN s.csat_score >= 4 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS csat_rate
  FROM surveys s
  WHERE s.response_date BETWEEN DATE '2025-11-24' AND DATE '2025-12-07'
  GROUP BY 1
)
SELECT
  days.response_date,
  COALESCE(daily.responses, 0) AS responses,
  daily.csat_rate
FROM days
LEFT JOIN daily ON days.response_date = daily.response_date
ORDER BY 1
```

## Reading the result

A normal weekday has 30 to 45 responses. The demo data returns zero rows for 2025-12-01 to
2025-12-03 (the `survey-gap-2025-12` incident). The calendar spine matters: without it the
missing days simply do not appear.

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
