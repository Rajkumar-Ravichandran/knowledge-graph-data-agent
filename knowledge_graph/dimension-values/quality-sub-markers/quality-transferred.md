---
id: quality-transferred
title: Transferred
type: dimension-value
last_verified: 2026-11-24
related: [transfer_rate, fcr_rate]
group: quality-sub-markers
available: true
table: contacts
predicate: c.transferred = TRUE
share: 0.18
---

# Transferred

## Profile

The contact was passed to another queue. About 18% of contacts. The numerator of
`transfer_rate`.

## Source column

`contacts.transferred` (boolean).

## Causal role

Mostly a symptom of non-resolution: about half of unresolved contacts are transferred,
against about 5% of resolved ones.

## Key quirks

- Never add transfer rate and the unresolved rate together as two independent problems;
  they overlap heavily.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
