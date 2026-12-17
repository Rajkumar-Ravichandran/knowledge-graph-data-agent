---
id: topic-billing
title: Billing topic
type: dimension-value
last_verified: 2026-11-24
related: [topic, team, contact-driver-taxonomy, acronym-collisions]
group: contact-topics
available: true
dimension: topic
table: contacts
predicate: c.topic = 'billing'
share: 0.25
---

# Billing topic

## Profile

Invoices, charges, payment methods and refunds. About a quarter of contacts.

## Source column

`contacts.topic = 'billing'`.

## Causal role

Confounder. FCR is about 74%, a little above the blended rate.

## Key quirks

- Not the same as the `billing` agent team (`agents.team = 'billing'`). Billing-topic
  contacts are routed to whoever is free, so most are handled by tier1 agents. See
  `acronym-collisions`.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
