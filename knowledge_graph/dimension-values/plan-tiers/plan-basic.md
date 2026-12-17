---
id: plan-basic
title: Basic plan
type: dimension-value
last_verified: 2026-11-24
related: [plan_tier, self_serve, plan-entitlements]
group: plan-tiers
available: true
dimension: plan_tier
table: customers
predicate: cu.plan_tier = 'basic'
share: 0.59
---

# Basic plan

## Profile

Entry plan for small teams. About 60% of accounts and 59% of contacts. Part of `self_serve`.

## Source column

`customers.plan_tier = 'basic'`.

## Causal role

Descriptive.

## Key quirks

- Volume dominates blended metrics: an "all customers" number is mostly a basic-plan number.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
