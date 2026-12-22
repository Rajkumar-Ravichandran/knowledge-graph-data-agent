---
id: my_pattern              # = filename stem
title: <The question this query answers>
type: sql-pattern
last_verified: YYYY-MM-DD
related: []                 # metrics, dimensions, analysis patterns that use it
queries_tables: []          # every table node in FROM / JOIN
computes_metrics: []        # metric node ids the query returns
---

## When to use

The question shape this pattern answers, and what to change to reuse it.

## SQL

```sql
-- Runnable as written against the demo warehouse. Keep every mandatory filter
-- (for example c.is_test = FALSE) and use literals exactly as the table node lists them.
SELECT COUNT(*) AS contact_volume
FROM contacts c
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-01-01' AND DATE '2025-01-31'
```

## Reading the result

What a normal result looks like, and what an abnormal one means.
