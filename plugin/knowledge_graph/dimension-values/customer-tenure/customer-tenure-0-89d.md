---
id: customer-tenure-0-89d
title: First 90 days
type: dimension-value
last_verified: 2026-11-24
related: [customers, new_customers, topic-how-to]
group: customer-tenure
available: true
table: customers
predicate: date_diff('day', cu.signup_date, c.contact_date) BETWEEN 0 AND 89
share: 0.08
---

# First 90 days

## Profile

Contacts during onboarding. About 8% of contacts. Same population as the `new_customers`
segment.

## Source column

`date_diff('day', cu.signup_date, c.contact_date) BETWEEN 0 AND 89`.

## Causal role

Confounder in onboarding analyses; the population the proactive-success team targets.

## Key quirks

- FCR (about 70%) is no different from tenured customers in the demo data. A real
  onboarding effect would show as a higher how-to share; check topic mix before claiming one.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
