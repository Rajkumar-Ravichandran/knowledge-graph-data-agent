---
id: topic-how-to
title: How-to topic
type: dimension-value
last_verified: 2026-11-24
related: [topic, fcr_rate]
group: contact-topics
available: true
dimension: topic
table: contacts
predicate: c.topic = 'how_to'
share: 0.30
---

# How-to topic

## Profile

"How do I set up X?" questions. The largest topic (about 30%) and the easiest to resolve.

## Source column

`contacts.topic = 'how_to'`. Underscore, not hyphen or space; `'how-to'` matches nothing.

## Causal role

Confounder. Highest FCR (about 83%) and lowest transfer rate (about 13%). A drop in how-to
share lowers blended FCR by mix alone.

## Key quirks

- The prime candidate for self-service. Deflection is not measurable here (see
  `deflection`), so a fall in how-to volume cannot be credited to self-service from this
  warehouse alone.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
