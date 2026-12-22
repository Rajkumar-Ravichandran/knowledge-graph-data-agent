---
id: agent-tenure-0-179d
title: First six months
type: dimension-value
last_verified: 2026-11-24
related: [agents, agent-ranking-policy]
group: agent-tenure
available: true
table: agents
predicate: date_diff('day', a.hire_date, c.contact_date) BETWEEN 0 AND 179
share: 0.09
---

# First six months

## Profile

Agents still ramping. About 9% of contacts.

## Source column

`date_diff('day', a.hire_date, c.contact_date) BETWEEN 0 AND 179`.

## Causal role

Lever. In a real operation this band carries longer handle times and lower FCR; the demo
data has no tenure effect (FCR about 71%, AHT about 8.5 minutes, same as everyone else).

## Key quirks

- Exclude this band from agent rankings, or rank it separately (`agent-ranking-policy`).

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
