---
id: agent_scorecard
title: Per-agent scorecard with a volume floor and tenure
type: sql-pattern
last_verified: 2026-11-24
related: [agent-ranking-policy, agent-hub-model, agent]
queries_tables: [contacts, agents]
computes_metrics: [fcr_rate, transfer_rate, aht_minutes]
---

## When to use

A team lead asks for their agents' numbers for a quarter. Applies the volume floor from
`agent-ranking-policy` and returns tenure so ramping agents can be set aside.

## SQL

```sql
SELECT
  a.agent_id,
  a.team,
  a.vendor,
  date_diff('day', a.hire_date, DATE '2025-10-01') AS tenure_days_at_start,
  COUNT(*) AS contact_volume,
  SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fcr_rate,
  SUM(CASE WHEN c.transferred THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS transfer_rate,
  SUM(c.handle_seconds) / 60.0 / COUNT(*) AS aht_minutes
FROM contacts c
JOIN agents a ON c.agent_id = a.agent_id
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-10-01' AND DATE '2025-12-31'
  AND a.team = 'tier1'
  AND a.vendor = 'inhouse'
GROUP BY 1, 2, 3, 4
HAVING COUNT(*) >= 100
ORDER BY fcr_rate DESC
```

## Reading the result

Expect FCR to spread from about 65% to 80% across the 38 agents in a quarter even though every
in-house tier1 agent has the same true rate in the demo data. That spread is the noise the
ranking policy guards against.

## Source

- `src-generator` — table structure, literals and mandatory filters.
- `src-profiling` — reported profile values and counts.
