---
id: topic-value             # file `topic-refund.md`, id `topic-refund`
title: <Topic name>
type: dimension-value
last_verified: YYYY-MM-DD
related: [topic, contact-driver-taxonomy]
group: contact-topics
available: true
dimension: topic
table: contacts
predicate: c.topic = '<literal>'
share: 0.0
---

# <Topic name>

## Profile

What customers contact about under this topic, and its place in `contact-driver-taxonomy`.

## Source column

`contacts.topic = '<literal>'` (lowercase, underscores).

## Causal role

Topic is set by the customer's problem, not by support. It confounds every vendor, team and
period comparison of FCR and transfer rate.

## Key quirks

Typical FCR, seasonality, incident sensitivity.
