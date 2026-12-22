---
id: quality-nps-promoter
title: Promoter (NPS 9 or 10)
type: dimension-value
last_verified: 2026-11-24
related: [nps, surveys]
group: quality-sub-markers
available: true
table: surveys
predicate: s.nps_score >= 9
share: 0.29
---

# Promoter (NPS 9 or 10)

## Profile

About 29% of survey responses are promoters and about 40% are detractors (0-6), which is
why 2025 NPS sits near -10.

## Source column

`surveys.nps_score >= 9`. Detractors: `s.nps_score <= 6`.

## Causal role

Outcome.

## Key quirks

- Report promoter and detractor shares next to NPS. The same NPS can come from very
  different splits.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
