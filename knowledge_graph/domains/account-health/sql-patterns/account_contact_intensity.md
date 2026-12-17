---
id: account_contact_intensity
title: Account health inputs for the last 90 days
type: sql-pattern
last_verified: 2026-11-24
related: [account-health-score, customer, topic-cancel, quality-csat-detractor]
queries_tables: [contacts, customers, surveys]
computes_metrics: [contact_volume]
---

## When to use

Building the monthly account health list. Returns one row per account with every input to
`account-health-score` and the score itself. Change the window to the 90 days ending on the
scoring date.

## SQL

```sql
WITH per_account AS (
  SELECT
    c.customer_id,
    cu.plan_tier,
    COUNT(*) AS contact_volume,
    SUM(CASE WHEN c.topic = 'cancel' THEN 1 ELSE 0 END) AS cancel_contacts,
    SUM(CASE WHEN c.resolved_first_contact THEN 0 ELSE 1 END) AS unresolved_contacts,
    SUM(CASE WHEN s.csat_score <= 2 THEN 1 ELSE 0 END) AS dissatisfied_surveys
  FROM contacts c
  JOIN customers cu ON c.customer_id = cu.customer_id
  LEFT JOIN surveys s ON s.contact_id = c.contact_id
  WHERE c.is_test = FALSE
    AND c.contact_date BETWEEN DATE '2025-10-03' AND DATE '2025-12-31'
  GROUP BY 1, 2
)
SELECT
  customer_id,
  plan_tier,
  contact_volume,
  cancel_contacts,
  unresolved_contacts,
  dissatisfied_surveys,
  CASE WHEN cancel_contacts > 0 THEN 40 ELSE 0 END
    + LEAST(unresolved_contacts * 10, 30)
    + CASE WHEN contact_volume >= 6 THEN 20 ELSE 0 END
    + CASE WHEN dissatisfied_surveys > 0 THEN 10 ELSE 0 END AS health_risk_points
FROM per_account
ORDER BY health_risk_points DESC, contact_volume DESC
```

## Reading the result

Accounts with no contacts in the window do not appear; they score 0 (healthy by default,
which is itself an assumption). The `LEFT JOIN` keeps contacts without a survey.

## Source

- `src-generator` — table structure, literals and mandatory filters.
