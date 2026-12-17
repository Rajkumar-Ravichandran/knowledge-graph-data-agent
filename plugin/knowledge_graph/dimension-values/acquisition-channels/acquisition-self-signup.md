---
id: acquisition-self-signup
title: Self signup (product-led)
type: dimension-value
last_verified: 2026-11-24
related: [acronym-collisions, self_serve]
group: acquisition-channels
available: false
---

# Self signup (product-led)

## Profile

Customers who started a trial on the website and converted without talking to sales.

## Source column

Not available. Do not proxy it with `plan_tier`: many self-signup accounts upgrade to pro.

## Causal role

Pre-treatment covariate.

## Key quirks

- Expected to carry a higher how-to share in the first 90 days.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
