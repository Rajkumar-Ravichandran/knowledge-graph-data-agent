---
id: agent-tenure-pre-hire
title: Contact dated before the agent's hire date (tenure unknown)
type: dimension-value
last_verified: 2026-11-24
related: [agents, agent, tenure-dates-precede-activity]
group: agent-tenure
available: true
table: agents
predicate: date_diff('day', a.hire_date, c.contact_date) < 0
share: 0.02
---

# Contact dated before the agent's hire date

## Profile

About 1,900 contacts (2%) between 2025-01-01 and 2025-05-18, handled by 16 agents whose
recorded `hire_date` is later than the contact.

## Source column

`date_diff('day', a.hire_date, c.contact_date) < 0`.

## Causal role

None; data-quality bucket.

## Key quirks

- Report as "tenure unknown". Likely cause in a real roster: `hire_date` holds the date of
  the latest contract or transfer, not the first day worked.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
