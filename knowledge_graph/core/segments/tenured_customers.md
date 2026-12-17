---
id: tenured_customers
title: Tenured customers (two years or more since signup)
type: segment
last_verified: 2026-11-24
related: [customers, contacts, new_customers, customer-tenure-730d-plus]
aliases: [tenured customers, long-tenure customers, loyal customers]
table: customers
filter: date_diff('day', cu.signup_date, c.contact_date) >= 730
---

## Definition

Contacts from customers who signed up at least 730 days before the contact. About 16% of
non-test contacts in 2025 (roughly 12,600).

## Caveats

- Like `new_customers`, the filter needs `contacts` joined.
- Signup dates start on 2023-01-01, so in 2025 this segment only holds customers from the
  first year of signups. It grows through the year by construction; do not read its volume
  growth as retention.

## Source

- `src-generator` — filter literals and the synthetic records are generated here.
- `src-ops-interviews` — operational meaning and segment terminology.
