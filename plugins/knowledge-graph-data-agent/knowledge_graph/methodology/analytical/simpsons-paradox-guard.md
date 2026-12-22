---
id: simpsons-paradox-guard
title: Check the subgroups before trusting a blended comparison
type: analytical
last_verified: 2026-11-24
related: [rate-mix-method, rca-rate-mix, agent-ranking-policy, vendor-performance-review]
---

## Rule

Before reporting that group A beats group B on a blended rate, compare them within the main
confounding dimension (topic for FCR and transfers, channel for AHT). If the within-group
comparison disagrees with the blended one, report the within-group result and explain the
mix.

## Why

A blended comparison can point the opposite way from every subgroup when the groups handle
different mixes. Illustration (not demo data): vendor X resolves 80% of how-to and 50% of bug
contacts, vendor Y 78% and 48%, so X is better on both. But if X gets mostly bugs and Y mostly
how-to questions, Y's blended FCR is higher. Ranking Y first would reward its easier mix.

The demo warehouse routes contacts randomly, so vendors and teams share a mix and blended
comparisons happen to be safe there. The milder form still appears over time: blended AHT
fell in 2025 while every channel was flat (`aht-mix-shift-2025`). Real routing is by skill,
which is exactly when the paradox bites.

## How to apply

1. Compute the comparison blended and within each value of the confounder.
2. Check the mix: each group's share of volume in each value.
3. If the direction flips, or the gap shrinks by more than half, lead with the within-group
   result and a mix-adjusted rate (each group's slice rates weighted by a common mix).
4. Agent rankings always use topic-adjusted rates (`agent-ranking-policy`).
