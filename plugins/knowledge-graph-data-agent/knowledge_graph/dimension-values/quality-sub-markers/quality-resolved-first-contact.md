---
id: quality-resolved-first-contact
title: Resolved on first contact
type: dimension-value
last_verified: 2026-11-24
related: [fcr_rate, csat_rate, csat-tracks-fcr]
group: quality-sub-markers
available: true
table: contacts
predicate: c.resolved_first_contact = TRUE
share: 0.71
---

# Resolved on first contact

## Profile

The contact needed no follow-up. About 71% of non-test contacts in 2025. The numerator of
`fcr_rate`.

## Source column

`contacts.resolved_first_contact` (boolean).

## Causal role

Mediator: resolution drives satisfaction. Surveyed contacts that were resolved score about
85% top-two box; unresolved ones about 34%.

## Key quirks

- Base population is all contacts; for survey cuts, restrict to surveyed contacts first.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
