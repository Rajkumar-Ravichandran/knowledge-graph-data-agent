---
id: nps_by_vendor
title: NPS and CSAT by vendor
type: sql-pattern
last_verified: 2026-11-24
related: [nps, csat_rate, vendor, vendor-performance-review]
queries_tables: [surveys, contacts, agents]
computes_metrics: [nps, csat_rate]
---

## When to use

Vendor scorecards. Surveys reach the vendor through `contacts` and then `agents`; the
contacts test filter applies even though no contacts metric is returned.

## SQL

```sql
SELECT
  a.vendor,
  100.0 * (SUM(CASE WHEN s.nps_score >= 9 THEN 1 ELSE 0 END)
         - SUM(CASE WHEN s.nps_score <= 6 THEN 1 ELSE 0 END)) / COUNT(*) AS nps,
  SUM(CASE WHEN s.csat_score >= 4 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS csat_rate,
  COUNT(*) AS responses
FROM surveys s
JOIN contacts c ON s.contact_id = c.contact_id
JOIN agents a ON c.agent_id = a.agent_id
WHERE c.is_test = FALSE
  AND s.response_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
GROUP BY 1
ORDER BY 1
```

## Reading the result

NPS is negative for every vendor in the demo data (about -9 to -12 for 2025), so compare
vendors with each other and with target, not with zero. Under 50 responses, report
"insufficient volume".

## Source

- `src-generator` — table structure, literals and mandatory filters used by these queries.
