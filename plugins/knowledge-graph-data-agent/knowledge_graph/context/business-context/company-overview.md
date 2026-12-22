---
id: company-overview
title: Acme Support at a glance
type: business-context
last_verified: 2026-11-24
related: [support-model, vendor-model, plan-entitlements, customer, contact]
---

## Context

Acme (a fictional company) sells a cloud help desk product to businesses. "Acme Support" is
the organisation that supports Acme's own customers: about 8,000 business accounts on three
plans (basic, pro, enterprise) across four regions (NA, EMEA, APAC, LATAM).

In 2025 the organisation handled about 77,000 contacts (roughly 240 on a weekday and 130 on
a weekend day) with 120 agents across three teams, half employed by Acme and half by two
outsourcing partners. About 18% of contacts get a survey response.

The headline scorecard has six metrics: contact volume, FCR, transfer rate, AHT, CSAT and
NPS. Targets live in `TARGETS.md`.

## Why it matters for analysis

- The org is small enough that weekly survey metrics for any segment smaller than "all
  customers" are noisy. Default to monthly for CSAT and NPS cuts.
- All of it is synthetic. Numbers in this knowledge graph describe the demo warehouse
  produced by `spa data generate` with the default seed.

## Source

`src-generator` and `src-profiling` in `SOURCES.md`.
