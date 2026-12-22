---
id: weekly_metric_trend
title: Weekly trend of a rate metric
type: sql-pattern
last_verified: 2026-11-24
related: [fcr_rate, contacts]
queries_tables: [contacts]
computes_metrics: [fcr_rate]
---

## When to use

Any "how has X trended" question at weekly grain. Swap the numerator for another
`contacts` metric; keep the mandatory filter.

## SQL

```sql
SELECT
  DATE_TRUNC('week', c.contact_date) AS week,
  SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fcr_rate,
  COUNT(*) AS volume
FROM contacts c
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-07-01' AND DATE '2025-09-30'
GROUP BY 1
ORDER BY 1
```

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
