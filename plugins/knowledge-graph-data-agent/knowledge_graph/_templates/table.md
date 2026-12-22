---
id: my_table
title: My table (one row per ...)
type: table
last_verified: YYYY-MM-DD
related: []
full_name: schema.my_table   # what goes in FROM
alias: t                     # canonical alias used by metrics, segments and patterns
grain: one row per <key>     # state it; unstated grain is how fan-out bugs ship
date_column: event_date
refresh: daily
columns:
  key: Primary key.
mandatory_filters:           # the query contract rejects queries without these
  - column: is_test
    sql: t.is_test = FALSE
    reason: Why this filter is required.
known_literals:              # values outside these lists raise a warning
  status: [active, closed]
joins:
  - table: other_table
    condition: t.other_id = o.other_id
---

## Purpose

What questions this table answers.

## Caveats

- Anything that silently produces wrong numbers.
