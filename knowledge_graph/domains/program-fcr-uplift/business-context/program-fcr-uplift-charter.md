---
id: program-fcr-uplift-charter
title: FCR uplift program charter (FY2026)
type: business-context
last_verified: 2026-11-24
related: [program-fcr-uplift-measurement, fcr_by_topic_quarter, fcr_rate, topic-bug, topic-cancel, friction-bug-reports]
---

## Context

**Problem.** Bug contacts resolve first time about 53% of the time and cancel contacts about
59%, against about 83% for how-to questions. Together they are about 30% of contacts and
drive a large share of transfers.

**Interventions.** Rewritten bug-triage articles with a checklist for collecting
reproduction steps; a retention script with pre-approved offers for cancel contacts.

**Baseline (FY2025, from `fcr_by_topic_quarter`).** Bug FCR about 53%, cancel about 59%,
blended about 70.6%.

**Targets.** Bug FCR 60% and cancel FCR 65% by Q4 FY2026. Contribution to blended FCR of
about two points (bug is about 20% of contacts, cancel about 10%), which is more than half
of the gap between the FY2025 actual and the FY2026 target
of 74% in `TARGETS.md`.

**Timeline (fictional).** Pilot with half of the tier1 groups in Q1 FY2026, chosen by coin
flip at team-by-vendor level; full rollout in Q3 if the pilot shows an effect.

## Why it matters for analysis

- A higher cancel FCR can mean more cancellations processed on the first call. The program
  tracks it alongside a retention measure, which does not exist in this warehouse.
- The FY2026 FCR target assumes the program works. If the pilot shows nothing, the target
  needs revisiting rather than an ITT score of "red" for the operation.

## Source

`src-program-office` in `SOURCES.md`.
