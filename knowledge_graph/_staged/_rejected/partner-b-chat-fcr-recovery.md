---
id: partner-b-chat-fcr-recovery
title: partner_b chat FCR back to its pre-incident level from 2025-08-18
type: finding
last_verified: 2026-11-24
related:
- partner-b-chat-fcr-drop
- fcr_rate
- vendor-partner-b
- channel-chat
finding_type: trend
date: 2025-09-08
status: active
metrics:
- fcr_rate
segments:
- outsourced
direction: up
staging:
  status: staged
  change_type: new
  target_node: log/findings/2025-09-08-partner-b-chat-fcr-recovery.md
  evidence: weekly_metric_trend filtered to partner_b chat, 2025-07-14 to 2025-09-07
    (about 185 contacts a week)
  proposed: 2026-11-24
rejected:
  date: '2026-12-22'
  note: Recovery is already documented in partner-b-chat-fcr-drop; do not add a duplicate
    finding.
---

## Summary

After two weeks at about 40% (2025-08-04 to 2025-08-17), `partner_b` chat FCR returned to
its usual range in the week of 2025-08-18 and stayed there: weekly values of about 74%, 65%
and 74% for the three weeks to 2025-09-07, against about 64% to 70% in the three weeks before
the incident. The recovery is complete; the vendor's structural gap remains.

## Evidence

Weekly FCR for `partner_b` x chat from `weekly_metric_trend` with a vendor and channel
filter. About 185 contacts a week, so single weeks move by several points from noise; the
three-week average (about 71%) is the comparison that matters.

## Implications

Close the follow-up on `partner-b-chat-fcr-drop`. Keep the weekly vendor-by-channel check.
