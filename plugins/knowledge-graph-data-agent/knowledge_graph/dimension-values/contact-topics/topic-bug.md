---
id: topic-bug
title: Bug report topic
type: dimension-value
last_verified: 2026-11-24
related: [topic, fcr_rate, transfer_rate, friction-bug-reports, program-fcr-uplift-charter]
group: contact-topics
available: true
dimension: topic
table: contacts
predicate: c.topic = 'bug'
share: 0.20
---

# Bug report topic

## Profile

Customers reporting that the product is not working as expected. About a fifth of contacts.

## Source column

`contacts.topic = 'bug'`.

## Causal role

Strong confounder: the lowest FCR of any topic (about 53%) and the highest transfer rate
(about 25%), because many bugs need engineering. A team that receives more bug contacts
looks worse with no change in its skill.

## Key quirks

- One of the two topics targeted by the FCR uplift program.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
