---
id: metric_by_vendor_channel
title: Rate metric by vendor and channel
type: sql-pattern
last_verified: 2026-11-24
related: [fcr_rate, vendor, channel, agents]
queries_tables: [contacts, agents]
computes_metrics: [fcr_rate]
---

## When to use

Localising a move to a vendor x channel cell. Join `agents` on `agent_id`.

## SQL

```sql
SELECT
  a.vendor,
  c.channel,
  SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fcr_rate,
  COUNT(*) AS volume
FROM contacts c
JOIN agents a ON c.agent_id = a.agent_id
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-08-04' AND DATE '2025-08-17'
GROUP BY 1, 2
ORDER BY 1, 2
```

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
