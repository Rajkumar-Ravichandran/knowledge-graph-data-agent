---
id: migration-plan-downgrade
title: Plan downgrade
type: dimension-value
last_verified: 2026-11-24
related: [plan_tier, topic-cancel]
group: migration-types
available: false
---

# Plan downgrade

## Profile

An account moving to a lower plan, often after a cancellation contact.

## Source column

Not available. Cancellation contacts (`topic-cancel`) are the closest signal, but a contact
is a request, not a completed downgrade.

## Causal role

Outcome for account-health work.

## Key quirks

- Do not count cancel contacts as downgrades.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
