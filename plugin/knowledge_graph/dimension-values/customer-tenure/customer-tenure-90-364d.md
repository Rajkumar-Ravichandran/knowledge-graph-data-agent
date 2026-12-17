---
id: customer-tenure-90-364d
title: 90 days to one year
type: dimension-value
last_verified: 2026-11-24
related: [customers]
group: customer-tenure
available: true
table: customers
predicate: date_diff('day', cu.signup_date, c.contact_date) BETWEEN 90 AND 364
share: 0.24
---

# 90 days to one year

## Profile

Established first-year customers. About 24% of contacts.

## Source column

`date_diff('day', cu.signup_date, c.contact_date) BETWEEN 90 AND 364`.

## Causal role

Descriptive.

## Key quirks

- None beyond the shared tenure caveats; metrics match the overall rates.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
