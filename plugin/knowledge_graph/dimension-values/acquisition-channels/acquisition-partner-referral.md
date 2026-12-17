---
id: acquisition-partner-referral
title: Partner referral
type: dimension-value
last_verified: 2026-11-24
related: [acronym-collisions, partner-channel-overview]
group: acquisition-channels
available: false
---

# Partner referral

## Profile

Customers referred or resold by a sales partner. The population of the `partner-channel`
domain.

## Source column

Not available. Never proxy it with the support vendor (`partner_a`, `partner_b`): those are
outsourcing partners, not sales partners.

## Causal role

Pre-treatment covariate.

## Key quirks

- The single most common mix-up in this knowledge graph; see `acronym-collisions`.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
