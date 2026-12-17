---
id: contact_volume
title: Contact volume
type: metric
last_verified: 2026-12-16
related: [contacts, volume-spike-triage]
aliases: [volume, contact volume, how many contacts, contact count, number of contacts, demand, support contacts, how many support contacts, number of support contacts]
table: contacts
numerator: COUNT(*)
volume: COUNT(*)
unit: count
direction: neutral
valid_range: [0, 10000000]
typical_range: [800, 2000]
typical_grain: week
min_volume: 1
date_column: c.contact_date
---

## Definition

Number of non-test contacts opened in the period.

## Caveats

- Weekends run at about 55% of weekday volume. Compare full weeks, not partial ones.
- Typical range is per week. A single day is about one seventh of it.

## Source

- `src-generator` — metric columns and synthetic outcomes are generated here.
- `src-profiling` — typical ranges and reported metric values come from the profiling queries.
