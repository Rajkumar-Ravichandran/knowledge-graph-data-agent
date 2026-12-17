---
id: partner-b-chat-fcr-drop
title: partner_b chat FCR fell about 27 points for two weeks in August 2025
type: finding
last_verified: 2026-11-24
related: [fcr_rate, vendor-partner-b, channel-chat, metric_by_vendor_channel, rca-rate-mix, partner-b-structural-fcr-gap]
finding_type: rca
date: 2025-08-25
status: active
metrics: [fcr_rate]
segments: [outsourced]
direction: down
---

## Summary

From 2025-08-04 to 2025-08-17, FCR on chat contacts handled by `partner_b` fell to about 40%
from about 67% in the eight weeks before. Phone and email at `partner_b`, and every channel
at the other vendors, were unchanged. Blended FCR fell from about 71.3% (four weeks before)
to about 66.8%, almost all of it from this one vendor-by-channel cell. The partner reported
a staffing change on its chat team for those two weeks. FCR returned to normal from the
week of 2025-08-18.

## Evidence

- `metric_by_vendor_channel` for 2025-08-04 to 2025-08-17: `partner_b` x chat at about 40%
  (about 360 contacts); every other cell between 66% and 74%.
- Same query for 2025-06-09 to 2025-08-03: `partner_b` x chat at about 67% (about 1,400
  contacts).
- `spa rca fcr_rate` with baseline 2025-07-21 to 2025-08-03: significant drop; top driver
  `vendor x channel = partner_b | chat`, mechanism rate, not mix.
- Weekly `partner_b` chat FCR: about 43% and 37% in the two affected weeks, 74% the week
  after.

## Implications

- Monitor vendor-by-channel cells weekly; the drop was diluted to under five points in the
  blended rate.
- This is separate from `partner_b`'s structural five-point gap
  (`partner-b-structural-fcr-gap`), which existed before and after.

## Source

- `src-profiling` — reported rates, counts and comparison windows come from profiling queries.
- `src-ops-interviews` — operational explanations and reported changes.
