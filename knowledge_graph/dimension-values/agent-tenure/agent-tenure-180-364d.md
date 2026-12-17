---
id: agent-tenure-180-364d
title: Six to twelve months
type: dimension-value
last_verified: 2026-11-24
related: [agents]
group: agent-tenure
available: true
table: agents
predicate: date_diff('day', a.hire_date, c.contact_date) BETWEEN 180 AND 364
share: 0.12
---

# Six to twelve months

## Profile

Agents past ramp-up but in their first year. About 12% of contacts.

## Source column

`date_diff('day', a.hire_date, c.contact_date) BETWEEN 180 AND 364`.

## Causal role

Lever (training) and confounder.

## Key quirks

- None beyond the shared tenure caveats.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
