---
id: self_serve
title: Self-serve customers (basic and pro plans)
type: segment
last_verified: 2026-11-24
related: [customers, plan_tier, enterprise]
aliases: [self-serve, self serve, smb, small business]
table: customers
filter: cu.plan_tier IN ('basic', 'pro')
---

## Definition

Contacts from customers on the basic or pro plans.

## Source

- `src-generator` — filter literals and the synthetic records are generated here.
- `src-ops-interviews` — operational meaning and segment terminology.
