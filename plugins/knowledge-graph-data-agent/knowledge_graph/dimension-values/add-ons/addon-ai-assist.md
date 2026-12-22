---
id: addon-ai-assist
title: AI reply assistant add-on
type: dimension-value
last_verified: 2026-11-24
related: [ai-assist-overview, customer]
group: add-ons
available: false
---

# AI reply assistant add-on

## Profile

A paid add-on that drafts replies for the customer's own help desk agents. Distinct from
the internal AI assist tool that Acme's support agents use (`ai-assist-overview`).

## Source column

Not available. Would come from a subscription line-items table joined on `customer_id`.
Until then, answer "add-on ownership is not in this warehouse".

## Causal role

Selection risk: early buyers are the most engaged accounts.

## Key quirks

- People confuse it with the internal agent tool; check which one a question means.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
