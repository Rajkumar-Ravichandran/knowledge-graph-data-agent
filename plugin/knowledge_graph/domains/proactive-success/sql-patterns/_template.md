---
id: proactive_success_my_pattern   # = filename stem
title: <Outreach question this answers>
type: sql-pattern
last_verified: YYYY-MM-DD
related: [proactive-success-playbook]
queries_tables: [contacts, customers]
computes_metrics: [contact_volume]
---

## When to use

The outreach question shape.

## SQL

```sql
SELECT c.customer_id, COUNT(*) AS contact_volume
FROM contacts c
JOIN customers cu ON c.customer_id = cu.customer_id
WHERE c.is_test = FALSE
  AND cu.plan_tier = 'enterprise'
  AND c.contact_date BETWEEN DATE '2025-12-01' AND DATE '2025-12-31'
GROUP BY 1
```
