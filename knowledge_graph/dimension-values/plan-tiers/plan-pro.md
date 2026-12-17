---
id: plan-pro
title: Pro plan
type: dimension-value
last_verified: 2026-11-24
related: [plan_tier, self_serve, plan-entitlements]
group: plan-tiers
available: true
dimension: plan_tier
table: customers
predicate: cu.plan_tier = 'pro'
share: 0.31
---

# Pro plan

## Profile

Mid-tier plan with automation features. About 30% of accounts and 31% of contacts. Part of
`self_serve`.

## Source column

`customers.plan_tier = 'pro'`.

## Causal role

Descriptive.

## Key quirks

- Metrics are within a point of basic on every measure in 2025.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
