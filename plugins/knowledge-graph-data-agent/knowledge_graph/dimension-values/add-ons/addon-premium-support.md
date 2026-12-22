---
id: addon-premium-support
title: Premium support add-on
type: dimension-value
last_verified: 2026-11-24
related: [plan-entitlements, plan_tier]
group: add-ons
available: false
---

# Premium support add-on

## Profile

Phone priority and extended hours for basic and pro accounts. Enterprise includes it.

## Source column

Not available. Do not infer it from `plan_tier`: only enterprise implies it.

## Causal role

Would change routing (priority queue), so it is a confounder for wait and handle time.

## Key quirks

- Buyers are skewed towards accounts that already call a lot.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
