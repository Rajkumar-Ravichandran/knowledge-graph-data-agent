---
id: topic-cancel
title: Cancellation topic
type: dimension-value
last_verified: 2026-11-24
related: [topic, fcr_rate, account-health-score, program-fcr-uplift-charter]
group: contact-topics
available: true
dimension: topic
table: contacts
predicate: c.topic = 'cancel'
share: 0.10
---

# Cancellation topic

## Profile

Customers asking to cancel or downgrade. About 10% of contacts, steady across plan tiers.

## Source column

`contacts.topic = 'cancel'`.

## Causal role

Confounder for FCR (about 59%, second lowest) and an input to account health: an account
with cancellation contacts is at risk regardless of how the contact went.

## Key quirks

- "Resolved first contact" on a cancel contact can mean the cancellation was processed. A
  higher FCR here is not automatically good news; pair it with retention data when that
  exists.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
