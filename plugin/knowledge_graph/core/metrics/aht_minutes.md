---
id: aht_minutes
title: Average handle time (minutes)
type: metric
last_verified: 2026-11-24
related: [contacts, channel, aht-mix-shift-2025]
aliases: [aht, handle time, average handle time]
table: contacts
numerator: SUM(c.handle_seconds) / 60.0
denominator: COUNT(*)
volume: COUNT(*)
unit: minutes
direction: lower_better
valid_range: [0.5, 120]
typical_range: [6, 10]
min_volume: 30
date_column: c.contact_date
---

## Definition

Mean agent handle time per non-test contact, in minutes.

## Caveats

- Channels differ a lot (phone ~10.6, chat ~7.4, email ~5.3 minutes). A change in
  channel mix moves the blended AHT even when no channel changed. Decompose by channel first.
- Test traffic has 1-second handle times; the mandatory `is_test` filter matters most here.

## Source

- `src-generator` — metric columns and synthetic outcomes are generated here.
- `src-profiling` — typical ranges and reported metric values come from the profiling queries.
