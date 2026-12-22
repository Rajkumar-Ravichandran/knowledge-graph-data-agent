---
id: transfer_rate_by_team
title: Transfer rate and FCR by agent team and vendor
type: sql-pattern
last_verified: 2026-11-24
related: [transfer_rate, fcr_rate, team, vendor, agents]
queries_tables: [contacts, agents]
computes_metrics: [transfer_rate, fcr_rate]
---

## When to use

"Which team transfers the most?" Transfers and FCR move together (an unresolved contact is
about ten times more likely to transfer), so return both and read them side by side.

## SQL

```sql
SELECT
  a.team,
  a.vendor,
  SUM(CASE WHEN c.transferred THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS transfer_rate,
  SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fcr_rate,
  COUNT(*) AS volume
FROM contacts c
JOIN agents a ON c.agent_id = a.agent_id
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-07-01' AND DATE '2025-09-30'
GROUP BY 1, 2
HAVING COUNT(*) >= 30
ORDER BY transfer_rate DESC
```

## Reading the result

`partner_b` cells sit at the top in every quarter: its transfer rate runs about three points
above the other vendors because its FCR runs about five points below. A team-level gap that
vanishes once you split by vendor is a vendor effect, not a team effect.

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
