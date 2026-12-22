---
id: fcr_by_topic_quarter
title: FCR by topic and quarter (program baseline)
type: sql-pattern
last_verified: 2026-11-24
related: [program-fcr-uplift-charter, fcr_rate, topic, topic-bug, topic-cancel]
queries_tables: [contacts]
computes_metrics: [fcr_rate]
---

## When to use

The FCR uplift program baseline, and later its tracking view. Add a pilot flag column once
assignment data exists.

## SQL

```sql
SELECT
  DATE_TRUNC('quarter', c.contact_date) AS quarter,
  c.topic,
  SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fcr_rate,
  SUM(CASE WHEN c.transferred THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS transfer_rate,
  COUNT(*) AS volume
FROM contacts c
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
  AND c.topic IN ('bug', 'cancel', 'how_to')
GROUP BY 1, 2
ORDER BY 1, 2
```

## Reading the result

`bug` sits near 53% and `cancel` near 59% in every quarter of 2025, with `how_to` near 83%
as the reference. Quarter-to-quarter moves of a point or two are noise.

## Source

- `src-generator` — table structure, literals and mandatory filters.
- `src-profiling` — reported profile values and counts.
