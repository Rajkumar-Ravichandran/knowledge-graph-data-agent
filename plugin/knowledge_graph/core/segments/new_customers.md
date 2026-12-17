---
id: new_customers
title: New customers (first 90 days after signup)
type: segment
last_verified: 2026-11-24
related: [customers, contacts, tenured_customers, customer-tenure-0-89d, tenure-dates-precede-activity]
aliases: [new customers, newly onboarded customers, onboarding customers]
table: customers
filter: date_diff('day', cu.signup_date, c.contact_date) BETWEEN 0 AND 89
---

## Definition

Contacts opened within 90 days of the customer's signup date. About 8% of non-test contacts
in 2025 (roughly 6,400 of 77,300).

## Caveats

- The filter compares a `customers` column with a `contacts` column, so it only works where
  `contacts` is joined (every metric in the demo warehouse joins it).
- About 17% of contacts are dated *before* the customer's signup date. They are excluded here
  on purpose; see the `tenure-dates-precede-activity` data incident.
- Tenure is measured at the contact, not today. A customer is "new" for some of their
  contacts and not for later ones.

## Source

- `src-generator` — filter literals and the synthetic records are generated here.
- `src-ops-interviews` — operational meaning and segment terminology.
