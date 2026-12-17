---
id: customer-tenure-pre-signup
title: Contact dated before signup (tenure unknown)
type: dimension-value
last_verified: 2026-11-24
related: [customers, tenure-dates-precede-activity, customer]
group: customer-tenure
available: true
table: customers
predicate: date_diff('day', cu.signup_date, c.contact_date) < 0
share: 0.17
---

# Contact dated before signup (tenure unknown)

## Profile

Contacts whose date is earlier than the account's recorded `signup_date`: about 17% of
non-test contacts in 2025 (roughly 13,400).

## Source column

`date_diff('day', cu.signup_date, c.contact_date) < 0`.

## Causal role

None. This is a data-quality bucket, not a customer group.

## Key quirks

- Always report it as its own row ("tenure unknown") so the other bands' shares add up.
  Never fold it into the newest band. See `tenure-dates-precede-activity`.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
