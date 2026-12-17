---
id: migration-plan-upgrade
title: Plan upgrade
type: dimension-value
last_verified: 2026-11-24
related: [plan_tier, customer]
group: migration-types
available: false
---

# Plan upgrade

## Profile

An account moving to a higher plan (basic to pro, pro to enterprise).

## Source column

Not available. `customers.plan_tier` holds today's plan only, so an upgraded account's
whole history reports under its new tier.

## Causal role

Event; good candidate for an event study.

## Key quirks

- Until upgrade events exist, say that per-tier trends mix in upgraded accounts.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
