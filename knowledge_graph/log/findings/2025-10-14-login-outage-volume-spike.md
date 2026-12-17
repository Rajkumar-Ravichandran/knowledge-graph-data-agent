---
id: login-outage-volume-spike
title: Login outage doubled contact volume in the week of 2025-10-06
type: finding
last_verified: 2026-11-24
related: [contact_volume, topic-login, topic_volume_vs_baseline, volume-spike-triage, friction-login-lockout]
finding_type: anomaly
date: 2025-10-14
status: active
metrics: [contact_volume]
segments: []
direction: up
---

## Summary

Contact volume in the week of 2025-10-06 was about 2,700, against about 1,300 in each of the
eight weeks before. The entire excess was `login` contacts (about 1,540 against a normal
190 or so), spread across every channel. An authentication outage on the customer sign-in
service ran 2025-10-06 to 2025-10-12. Volume returned to normal the following week.

## Evidence

- `topic_volume_vs_baseline` for the week of 2025-10-06: `login` far above its trailing
  eight-week mean (z-score well above 3); every other topic within one standard deviation.
- Login contacts in the outage week by channel: about 59% of phone, 55% of email and 55% of
  chat contacts were login.
- `spa rca contact_volume`, baseline 2025-09-29 to 2025-10-05: significant rise; top driver
  `topic = login`.
- FCR for login contacts held at about 70% during the outage: agents had a known workaround.

## Implications

- October 2025 volume is above plan only because of this week. Exclude it from forecasts and
  topic baselines.
- Pattern to reuse: one topic up across all channels at once is a product incident, not a
  staffing problem (`volume-spike-triage`).

## Source

- `src-profiling` — reported rates, counts and comparison windows come from profiling queries.
- `src-ops-interviews` — operational explanations and reported changes.
