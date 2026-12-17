---
id: survey_metric_by_segment
title: Survey metric by customer segment
type: sql-pattern
last_verified: 2026-11-24
related: [csat_rate, surveys, customers, plan_tier]
queries_tables: [surveys, contacts, customers]
computes_metrics: [csat_rate]
---

## When to use

CSAT or NPS for a customer segment. Surveys join to customers through `contacts`, so the
contacts test filter still applies.

## SQL

```sql
SELECT
  cu.plan_tier,
  SUM(CASE WHEN s.csat_score >= 4 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS csat_rate,
  COUNT(*) AS responses
FROM surveys s
JOIN contacts c ON s.contact_id = c.contact_id
JOIN customers cu ON c.customer_id = cu.customer_id
WHERE c.is_test = FALSE
  AND s.response_date BETWEEN DATE '2025-10-01' AND DATE '2025-12-31'
GROUP BY 1
ORDER BY 1
```

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
