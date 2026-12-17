---
id: quality-csat-detractor
title: Dissatisfied survey (CSAT 1 or 2)
type: dimension-value
last_verified: 2026-11-24
related: [csat_rate, surveys]
group: quality-sub-markers
available: true
table: surveys
predicate: s.csat_score <= 2
share: 0.17
---

# Dissatisfied survey (CSAT 1 or 2)

## Profile

The bottom-two box: about 17% of survey responses in 2025.

## Source column

`surveys.csat_score <= 2`. Share is of survey responses, not of contacts.

## Causal role

Outcome. Watching the bottom box separately catches cases where CSAT holds steady while
strongly negative answers grow and neutral ones shrink.

## Key quirks

- A score of 3 is neither satisfied nor dissatisfied; it counts against `csat_rate` but not
  here.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
