---
id: account_health_my_pattern   # = filename stem
title: <Account-level question this answers>
type: sql-pattern
last_verified: YYYY-MM-DD
related: [account-health-score]
queries_tables: [contacts, customers]
computes_metrics: [contact_volume]
---

## When to use

The account-level question shape.

## SQL

```sql
SELECT c.customer_id, COUNT(*) AS contact_volume
FROM contacts c
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-10-03' AND DATE '2025-12-31'
GROUP BY 1
```
