---
id: csat_by_resolution_outcome
title: CSAT split by whether the contact was resolved first time
type: sql-pattern
last_verified: 2026-11-24
related: [csat_rate, fcr_rate, surveys, contacts, csat-tracks-fcr]
queries_tables: [surveys, contacts]
computes_metrics: [csat_rate]
---

## When to use

Explaining a CSAT move. Most of CSAT is explained by FCR, so first check whether the
resolved/unresolved split changed or the satisfaction within each group changed.

## SQL

```sql
SELECT
  c.resolved_first_contact,
  SUM(CASE WHEN s.csat_score >= 4 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS csat_rate,
  COUNT(*) AS responses
FROM surveys s
JOIN contacts c ON s.contact_id = c.contact_id
WHERE c.is_test = FALSE
  AND s.response_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
GROUP BY 1
ORDER BY 1
```

## Reading the result

In 2025, resolved contacts score about 85% top-two box and unresolved ones about 34%. That
gap is the reason a vendor's FCR drop shows up in its CSAT a few days later.

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
