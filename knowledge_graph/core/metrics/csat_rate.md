---
id: csat_rate
title: Customer satisfaction rate (CSAT)
type: metric
last_verified: 2026-11-24
related: [surveys, nps, fcr_rate, survey-gap-2025-12]
aliases: [csat, satisfaction, customer satisfaction]
table: surveys
numerator: SUM(CASE WHEN s.csat_score >= 4 THEN 1 ELSE 0 END)
denominator: COUNT(*)
volume: COUNT(*)
unit: rate
direction: higher_better
valid_range: [0, 1]
typical_range: [0.55, 0.85]
min_volume: 30
date_column: s.response_date
---

## Definition

Share of survey responses scoring 4 or 5 on the 1-5 satisfaction scale ("top-two box").

## Caveats

- Dated by `response_date`, not contact date.
- Low response volume: segments under 30 responses are not reported.

## Source

- `src-generator` — metric columns and synthetic outcomes are generated here.
- `src-profiling` — typical ranges and reported metric values come from the profiling queries.
