---
id: channel-phone
title: Phone
type: dimension-value
last_verified: 2026-11-24
related: [channel, aht_minutes, aht-mix-shift-2025]
group: channels
available: true
dimension: channel
table: contacts
predicate: c.channel = 'phone'
share: 0.44
---

# Phone

## Profile

Live voice calls. The largest channel in 2025 (about 44% of non-test contacts) but shrinking:
roughly half of contacts in January, under 40% by December.

## Source column

`contacts.channel = 'phone'`.

## Causal role

Confounder for AHT. Phone contacts take about 10.6 minutes against 7.4 for chat and 5.3 for
email, so any shift away from phone lowers blended AHT with no change in productivity.

## Key quirks

- Phone FCR and transfer rate are the same as the other channels in the demo data; only
  handle time differs.
- During the 2025-10-06 login outage, phone took the largest share of the extra contacts.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
