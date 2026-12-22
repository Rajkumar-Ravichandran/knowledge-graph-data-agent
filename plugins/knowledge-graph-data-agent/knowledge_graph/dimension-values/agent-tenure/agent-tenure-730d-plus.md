---
id: agent-tenure-730d-plus
title: Two years or more
type: dimension-value
last_verified: 2026-11-24
related: [agents]
group: agent-tenure
available: true
table: agents
predicate: date_diff('day', a.hire_date, c.contact_date) >= 730
share: 0.54
---

# Two years or more

## Profile

Veteran agents. Over half of contacts (about 54%), because most of the roster was hired in
2021-2023.

## Source column

`date_diff('day', a.hire_date, c.contact_date) >= 730`.

## Causal role

Confounder.

## Key quirks

- The roster has no leavers: an agent who left is simply absent. Veteran share is therefore
  overstated for early 2025 compared with a real roster with attrition.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
