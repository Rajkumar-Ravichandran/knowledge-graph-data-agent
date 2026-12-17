---
id: topic_volume_vs_baseline
title: Weekly volume by topic against a trailing eight-week baseline
type: sql-pattern
last_verified: 2026-11-24
related: [contact_volume, topic, volume-spike-triage, login-outage-volume-spike]
queries_tables: [contacts]
computes_metrics: [contact_volume]
---

## When to use

First step of `volume-spike-triage`: which topic is above its own recent normal, and by how
many standard deviations. Change the outer date filter to the week under review.

## SQL

```sql
WITH weekly AS (
  SELECT
    DATE_TRUNC('week', c.contact_date) AS week,
    c.topic,
    COUNT(*) AS contact_volume
  FROM contacts c
  WHERE c.is_test = FALSE
    AND c.contact_date BETWEEN DATE '2025-08-11' AND DATE '2025-10-12'
  GROUP BY 1, 2
),
scored AS (
  SELECT
    week,
    topic,
    contact_volume,
    AVG(contact_volume) OVER (
      PARTITION BY topic ORDER BY week ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING
    ) AS baseline_mean,
    STDDEV_SAMP(contact_volume) OVER (
      PARTITION BY topic ORDER BY week ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING
    ) AS baseline_sd
  FROM weekly
)
SELECT
  week,
  topic,
  contact_volume,
  ROUND(baseline_mean, 1) AS baseline_mean,
  ROUND((contact_volume - baseline_mean) / NULLIF(baseline_sd, 0), 1) AS z_score
FROM scored
WHERE week = DATE '2025-10-06'
ORDER BY z_score DESC
```

## Reading the result

A z-score above 3 for one topic, with the other topics near 0, is an incident-shaped spike.
In the demo data the week of 2025-10-06 shows `login` far above its baseline of about 190
contacts a week.

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
