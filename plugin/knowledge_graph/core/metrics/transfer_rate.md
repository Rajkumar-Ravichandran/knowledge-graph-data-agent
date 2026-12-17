---
id: transfer_rate
title: Transfer rate
type: metric
last_verified: 2026-11-24
related: [contacts, fcr_rate]
aliases: [transfers, transfer, transfer percentage]
table: contacts
numerator: SUM(CASE WHEN c.transferred THEN 1 ELSE 0 END)
denominator: COUNT(*)
volume: COUNT(*)
unit: rate
direction: lower_better
valid_range: [0, 1]
typical_range: [0.10, 0.25]
min_volume: 30
date_column: c.contact_date
---

## Definition

Share of non-test contacts transferred to another queue.

## Caveats

- Strongly coupled to FCR: unresolved contacts are about ten times more likely to transfer.

## Source

- `src-generator` — metric columns and synthetic outcomes are generated here.
- `src-profiling` — typical ranges and reported metric values come from the profiling queries.
