---
id: rate_mix_inputs
title: Inputs for a rate/mix decomposition
type: sql-pattern
last_verified: 2026-11-24
related: [rca-rate-mix, aht_minutes, channel]
queries_tables: [contacts]
computes_metrics: [aht_minutes]
---

## When to use

Feeding `spa.analytics.rate_mix.decompose`: per-slice numerator and volume for a baseline
and a current period, so the change splits into rate and mix effects.

## SQL

```sql
SELECT
  CASE WHEN c.contact_date < DATE '2025-07-01' THEN 'baseline' ELSE 'current' END AS period,
  c.channel AS slice,
  SUM(c.handle_seconds) / 60.0 AS numerator,
  COUNT(*) AS volume
FROM contacts c
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
GROUP BY 1, 2
ORDER BY 1, 2
```

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
