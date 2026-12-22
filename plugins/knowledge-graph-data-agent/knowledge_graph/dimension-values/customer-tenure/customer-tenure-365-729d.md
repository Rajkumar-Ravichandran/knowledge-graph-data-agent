---
id: customer-tenure-365-729d
title: One to two years
type: dimension-value
last_verified: 2026-11-24
related: [customers]
group: customer-tenure
available: true
table: customers
predicate: date_diff('day', cu.signup_date, c.contact_date) BETWEEN 365 AND 729
share: 0.34
---

# One to two years

## Profile

The largest band (about 34% of contacts), because signups in the demo data are spread
evenly over 2023-2025.

## Source column

`date_diff('day', cu.signup_date, c.contact_date) BETWEEN 365 AND 729`.

## Causal role

Descriptive.

## Key quirks

- Its share is an artefact of the signup window, not of customer behaviour.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
