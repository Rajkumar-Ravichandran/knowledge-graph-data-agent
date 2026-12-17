---
id: tenure-dates-precede-activity
title: Signup and hire dates later than the contacts they relate to
type: data-incident
last_verified: 2026-11-24
related: [customers, agents, customer-tenure-pre-signup, agent-tenure-pre-hire, new_customers, customer, agent]
affects_metrics: []
start: 2025-01-01
end: 2025-12-31
status: open
---

## Impact

Two snapshot columns are later than activity they should precede:

- `customers.signup_date`: about 13,400 non-test contacts in 2025 (17%) are dated before the
  account's recorded signup date.
- `agents.hire_date`: about 1,900 contacts (2%) between 2025-01-01 and 2025-05-18 were
  handled by 16 agents before their recorded hire date.

Headline metrics are not affected (`affects_metrics` is empty on purpose, so the resolver
does not attach this caveat to every question). Any analysis by customer tenure or agent
tenure is: naive bands put these contacts in the newest band or drop them silently.

## Detection

`date_diff('day', cu.signup_date, c.contact_date) < 0` and
`date_diff('day', a.hire_date, c.contact_date) < 0` on the joined tables.

## Workaround

Report them as a separate "tenure unknown" band (`customer-tenure-pre-signup`,
`agent-tenure-pre-hire`). The `new_customers` segment excludes them. Likely cause in a real
system: the columns hold the latest contract or re-activation date, not the first one.
Status stays open until the source provides an original-start-date column.

## Source

- `src-generator` — planted data gaps and synthetic incident records.
- `src-profiling` — observed incident counts and date windows.
