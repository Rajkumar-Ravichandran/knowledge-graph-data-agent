---
id: agent_hub_my_pattern    # = filename stem
title: <Agent-level question this answers>
type: sql-pattern
last_verified: YYYY-MM-DD
related: [agent-ranking-policy]
queries_tables: [contacts, agents]
computes_metrics: []
---

## When to use

The agent-level question shape.

## SQL

```sql
SELECT a.agent_id, COUNT(*) AS contact_volume
FROM contacts c
JOIN agents a ON c.agent_id = a.agent_id
WHERE c.is_test = FALSE
  AND c.contact_date BETWEEN DATE '2025-10-01' AND DATE '2025-12-31'
GROUP BY 1
HAVING COUNT(*) >= 100
```
