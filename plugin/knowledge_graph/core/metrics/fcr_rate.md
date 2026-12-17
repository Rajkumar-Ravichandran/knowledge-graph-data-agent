---
id: fcr_rate
title: First-contact resolution rate (FCR)
type: metric
last_verified: 2026-11-24
related: [contacts, transfer_rate, vendor, rca-rate-mix]
aliases: [fcr, first contact resolution, first-contact resolution, resolution rate]
table: contacts
numerator: SUM(CASE WHEN c.resolved_first_contact THEN 1 ELSE 0 END)
denominator: COUNT(*)
volume: COUNT(*)
unit: rate
direction: higher_better
valid_range: [0, 1]
typical_range: [0.60, 0.80]
min_volume: 30
date_column: c.contact_date
---

## Definition

Share of non-test contacts resolved without a follow-up contact:
resolved-first-contact contacts divided by all contacts.

## Caveats

- FCR varies by topic mix (bugs resolve far less often than how-to questions). Run a
  rate/mix decomposition before blaming a team or vendor for a move.

## Source

- `src-generator` — metric columns and synthetic outcomes are generated here.
- `src-profiling` — typical ranges and reported metric values come from the profiling queries.
