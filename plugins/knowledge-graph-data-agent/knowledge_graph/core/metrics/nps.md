---
id: nps
title: Net promoter score (NPS)
type: metric
last_verified: 2026-11-24
related: [surveys, csat_rate]
aliases: [net promoter score, promoter score]
table: surveys
numerator: 100.0 * (SUM(CASE WHEN s.nps_score >= 9 THEN 1 ELSE 0 END) - SUM(CASE WHEN s.nps_score <= 6 THEN 1 ELSE 0 END))
denominator: COUNT(*)
volume: COUNT(*)
unit: score
direction: higher_better
valid_range: [-100, 100]
typical_range: [-40, 30]
min_volume: 50
date_column: s.response_date
---

## Definition

Percentage of promoters (9-10) minus percentage of detractors (0-6) among survey responses.

## Caveats

- NPS is noisy at small volume; use at least 50 responses.

## Source

- `src-generator` — metric columns and synthetic outcomes are generated here.
- `src-profiling` — typical ranges and reported metric values come from the profiling queries.
