---
id: plan-enterprise
title: Enterprise plan
type: dimension-value
last_verified: 2026-11-24
related: [plan_tier, enterprise, plan-entitlements, proactive-success-playbook]
group: plan-tiers
available: true
dimension: plan_tier
table: customers
predicate: cu.plan_tier = 'enterprise'
share: 0.10
---

# Enterprise plan

## Profile

Large accounts with a named success manager. About 10% of accounts and contacts. Same
population as the `enterprise` segment.

## Source column

`customers.plan_tier = 'enterprise'`.

## Causal role

Descriptive. Entitled to proactive outreach (`proactive-success-playbook`).

## Key quirks

- Only about 1,400 survey responses in 2025, roughly 115 a month: monthly CSAT is
  reportable, weekly is not.
- Enterprise CSAT (about 68%) and NPS (about -13) run slightly below self-serve in 2025.
  Check significance before reporting it as a gap.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
