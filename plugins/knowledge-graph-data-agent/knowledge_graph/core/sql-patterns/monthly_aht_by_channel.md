---
id: monthly_aht_by_channel
title: Monthly AHT and channel share, to separate rate from mix
type: sql-pattern
last_verified: 2026-11-24
related: [aht_minutes, channel, rate-mix-method, aht-mix-shift-2025]
queries_tables: [contacts]
computes_metrics: [aht_minutes, contact_volume]
---

## When to use

Any AHT trend question. Returns per-channel AHT and each channel's share of the month's
volume, so a reader can see at a glance whether the channels or the mix moved.

## SQL

```sql
SELECT
  DATE_TRUNC('month', c.contact_date) AS month,
  c.channel,
  SUM(c.handle_seconds) / 60.0 / COUNT(*) AS aht_minutes,
  COUNT(*) AS contact_volume,
  COUNT(*) * 1.0 / SUM(COUNT(*)) OVER (PARTITION BY DATE_TRUNC('month', c.contact_date)) AS channel_share
FROM contacts c
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
GROUP BY 1, 2
ORDER BY 1, 2
```

## Reading the result

Per-channel AHT is flat all year (phone about 10.6, chat 7.4, email 5.3 minutes) while chat's
share rises from about 31% in January to about 45% in December.

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
