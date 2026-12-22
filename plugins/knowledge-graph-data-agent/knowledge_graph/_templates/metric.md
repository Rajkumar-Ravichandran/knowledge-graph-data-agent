---
id: my_metric            # equals the filename stem
title: My metric (abbreviation)
type: metric
last_verified: YYYY-MM-DD
related: []              # bare node ids
aliases: []              # words users say for this metric
table: my_table          # id of the table node it is computed on
numerator: SUM(CASE WHEN t.flag THEN 1 ELSE 0 END)
denominator: COUNT(*)    # omit for counts
volume: COUNT(*)
unit: rate               # count | rate | minutes | score | dollars
direction: higher_better # higher_better | lower_better | neutral
valid_range: [0, 1]      # values outside this are impossible: the judge fails them
typical_range: [0.5, 0.9]
min_volume: 30
date_column: t.event_date
---

## Definition

One plain sentence a new analyst can check against the SQL.

## Caveats

- What trips people up: filters, case of literals, grain, known data gaps.
