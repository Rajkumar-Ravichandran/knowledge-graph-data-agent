---
id: plan-value              # e.g. plan-pro
title: <Plan name>
type: dimension-value
last_verified: YYYY-MM-DD
related: [plan_tier]
group: plan-tiers
available: true
dimension: plan_tier
table: customers
predicate: cu.plan_tier = '<literal>'
share: 0.0
---

# <Plan name>

## Profile

What the plan includes and what support it is entitled to (`plan-entitlements`).

## Source column

`customers.plan_tier = '<literal>'` (lowercase).

## Causal role

Descriptive; a confounder when entitlements change routing.

## Key quirks

Current-value snapshot, upgrades.
