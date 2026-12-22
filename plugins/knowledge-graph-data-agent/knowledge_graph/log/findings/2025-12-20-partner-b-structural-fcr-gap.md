---
id: partner-b-structural-fcr-gap
title: partner_b FCR runs about five points below the other vendors all year
type: finding
last_verified: 2026-11-24
related: [fcr_rate, transfer_rate, vendor-partner-b, vendor-model, vendor-performance-review, partner-b-chat-fcr-drop]
finding_type: trend
date: 2025-12-20
status: active
metrics: [fcr_rate, transfer_rate]
segments: [outsourced]
direction: down
---

## Summary

In every quarter of 2025, `partner_b` FCR was 66% to 68% while in-house and `partner_a` were
72% to 73%: a gap of about five points that does not depend on channel or topic. Its
transfer rate is about three points higher (20% against 17%) as a consequence. The gap is
present in every month, including those far from the August chat incident, so it is
structural.

## Evidence

- Quarterly FCR by vendor (`metric_by_vendor_channel` without the channel split): Q1 about
  67.7% against 71.7% (in-house) and 72.4% (`partner_a`); Q4 about 67.1% against 73.1% and
  72.7%.
- Within each topic the gap is about the same size, so it is not topic mix (routing is
  random; see `vendor-model`).
- `transfer_rate_by_team`: `partner_b` rows top the transfer ranking in every team.

## Implications

- `partner_b` misses its fictional 70% FCR contract term every month; this is a contract
  conversation, not an incident.
- Moving 10% of volume from `partner_b` to in-house would lift blended FCR by about half a
  point, a useful scale for planning.

## Source

- `src-profiling` — reported rates, counts and comparison windows come from profiling queries.
- `src-ops-interviews` — operational explanations and reported changes.
