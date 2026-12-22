---
id: enterprise_repeat_contact_accounts
title: Monthly outreach candidates (enterprise accounts with repeat or cancel contacts)
type: sql-pattern
last_verified: 2026-11-24
related: [proactive-success-playbook, enterprise, account-health-score]
queries_tables: [contacts, customers]
computes_metrics: [contact_volume, fcr_rate]
---

## When to use

Rules 1 and 2 of `proactive-success-playbook` for one month. Change the dates to the
previous calendar month.

## SQL

```sql
SELECT
  c.customer_id,
  cu.region,
  COUNT(*) AS contact_volume,
  SUM(CASE WHEN c.topic = 'cancel' THEN 1 ELSE 0 END) AS cancel_contacts,
  SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fcr_rate
FROM contacts c
JOIN customers cu ON c.customer_id = cu.customer_id
WHERE c.is_test = FALSE
  AND cu.plan_tier = 'enterprise'
  AND c.contact_date BETWEEN DATE '2025-12-01' AND DATE '2025-12-31'
GROUP BY 1, 2
HAVING COUNT(*) >= 3 OR SUM(CASE WHEN c.topic = 'cancel' THEN 1 ELSE 0 END) > 0
ORDER BY cancel_contacts DESC, contact_volume DESC
```

## Reading the result

December 2025 returns about 36 accounts with three or more contacts, plus the accounts with a
cancellation contact. A list much longer than usual points to an incident (check
`topic_volume_vs_baseline`) rather than to that many troubled accounts.

## Source

- `src-generator` — table structure, literals and mandatory filters.
- `src-profiling` — reported profile values and counts.
