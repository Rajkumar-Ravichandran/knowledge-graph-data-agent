---
id: agent-tenure-band       # e.g. agent-tenure-0-179d
title: <Band label>
type: dimension-value
last_verified: YYYY-MM-DD
related: [agents]
group: agent-tenure
available: true
table: agents
predicate: date_diff('day', a.hire_date, c.contact_date) BETWEEN <lo> AND <hi>
share: 0.0
---

# <Band label>

## Profile

Agents in the band, measured at the contact date.

## Source column

Derived from `agents.hire_date` and `contacts.contact_date`. Needs the
`c.agent_id = a.agent_id` join. No `dimension` node, so not an RCA candidate.

## Causal role

A lever (hiring and training) and a confounder for vendor comparisons, because vendors
hire at different times.

## Key quirks

Negative tenure, roster snapshot effects.
