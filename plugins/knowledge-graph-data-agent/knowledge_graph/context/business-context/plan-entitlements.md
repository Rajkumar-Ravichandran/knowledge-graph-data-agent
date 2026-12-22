---
id: plan-entitlements
title: What each plan is entitled to from support
type: business-context
last_verified: 2026-11-24
related: [plan_tier, plan-basic, plan-pro, plan-enterprise, enterprise, self_serve, proactive-success-playbook]
---

## Context

| Plan | Share of accounts | Channels | Extras |
|---|---|---|---|
| basic | about 60% | chat, email; phone in business hours | none |
| pro | about 30% | all channels | priority chat |
| enterprise | about 10% | all channels, extended hours | named success manager, proactive outreach, quarterly review |

Entitlements are policy, not routing logic: in the demo data every plan is served by the same
agents at the same speed.

## Why it matters for analysis

- Enterprise accounts contact support about as often as others (roughly 9.8 contacts per
  account in 2025, against 9.6 for basic). A plan-level difference in contact rate would be a
  finding; there is none here.
- "Self-serve" in this KG means basic plus pro (the `self_serve` segment), not "used
  self-service".

## Source

`src-plan-policy` in `SOURCES.md`.
