---
id: program_fcr_uplift_my_pattern   # = filename stem
title: <Program question this answers>
type: sql-pattern
last_verified: YYYY-MM-DD
related: [program-fcr-uplift-charter]
queries_tables: [contacts]
computes_metrics: [fcr_rate]
---

## When to use

The program question shape.

## SQL

```sql
SELECT c.topic,
       SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fcr_rate
FROM contacts c
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
GROUP BY 1
```
