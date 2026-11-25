---
id: output-format-spec
title: Output format for analysis deliverables
type: analytical
last_verified: 2026-11-24
related: [significance-policy, rca-rate-mix]
---

## Rules

Every deliverable (an RCA, a business review, an ad-hoc analysis) is markdown with these
sections, in order. The L1 judge (`spa judge`) checks them.

1. `## Answer`: one to three sentences that answer the question.
2. `## Evidence`: the numbers behind the answer, each traceable to a query or tool output.
3. `## Method`: the tables, filters and date ranges used.
4. `## Caveats`: data incidents, low volume, or anything that limits the conclusion.
5. `## SIGNALS`: machine-readable lines, one per claim:
   `SIGNAL | metric=<id> | segment=<id or all> | direction=<up|down|flat> | value=<number>`,
   with the value in the metric's own units and at least 3 significant digits (`0.668`, not `0.67`)

## Style

- Rates as percentages with one decimal (`71.9%`), minutes with one decimal.
- State the period and the comparison period every time.
- Never present a number that no query returned.
