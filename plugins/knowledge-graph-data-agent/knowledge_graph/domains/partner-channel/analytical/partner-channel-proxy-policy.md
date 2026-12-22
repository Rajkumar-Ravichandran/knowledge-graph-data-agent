---
id: partner-channel-proxy-policy
title: Do not proxy partner-sourced accounts
type: analytical
last_verified: 2026-11-24
related: [partner-channel-overview, acronym-collisions, outsourced, external-kb-policy]
---

## Rule

When a question needs partner-sourced or partner-managed accounts, answer that the data is
not available. Do not substitute any column that exists.

## Why

Every available stand-in is wrong in a way that looks plausible:

- `vendor IN ('partner_a', 'partner_b')` (the `outsourced` segment) selects *agents* employed
  by outsourcing partners. It says nothing about how the customer was acquired.
- `plan_tier = 'enterprise'` overlaps with reseller deals but also holds every direct
  enterprise sale.
- Region is unrelated to channel.

A confident number built on a proxy is worse than "not available": it gets reused.

## How to apply

- Reply: "Partner-sourced accounts are not identified in this warehouse. To answer this we
  would need an account-level partner flag." Offer the closest *honest* alternative (for
  example, the same metric for all customers) and label it as not partner-specific.
- If a user supplies a list of partner-sourced customer ids, treat it as external data and
  follow `external-kb-policy`.

## Source

- `src-partner-team` — partner classifications and open measurement questions.
- `src-vendor-contracts` — contractual definitions for partner vendors.
