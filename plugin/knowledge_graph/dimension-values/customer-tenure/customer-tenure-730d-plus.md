---
id: customer-tenure-730d-plus
title: Two years or more
type: dimension-value
last_verified: 2026-11-24
related: [customers, tenured_customers]
group: customer-tenure
available: true
table: customers
predicate: date_diff('day', cu.signup_date, c.contact_date) >= 730
share: 0.16
---

# Two years or more

## Profile

Long-standing accounts. About 16% of contacts. Same population as `tenured_customers`.

## Source column

`date_diff('day', cu.signup_date, c.contact_date) >= 730`.

## Causal role

Descriptive.

## Key quirks

- Grows through 2025 by construction (only 2023 signups qualify, more of them each month).

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
