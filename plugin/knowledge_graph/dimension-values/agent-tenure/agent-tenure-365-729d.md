---
id: agent-tenure-365-729d
title: One to two years
type: dimension-value
last_verified: 2026-11-24
related: [agents]
group: agent-tenure
available: true
table: agents
predicate: date_diff('day', a.hire_date, c.contact_date) BETWEEN 365 AND 729
share: 0.23
---

# One to two years

## Profile

Experienced agents. About 23% of contacts.

## Source column

`date_diff('day', a.hire_date, c.contact_date) BETWEEN 365 AND 729`.

## Causal role

Confounder.

## Key quirks

- None beyond the shared tenure caveats.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
