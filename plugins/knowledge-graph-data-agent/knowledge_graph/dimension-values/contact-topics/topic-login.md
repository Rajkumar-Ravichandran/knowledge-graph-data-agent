---
id: topic-login
title: Login topic
type: dimension-value
last_verified: 2026-11-24
related: [topic, contact_volume, login-outage-volume-spike, friction-login-lockout]
group: contact-topics
available: true
dimension: topic
table: contacts
predicate: c.topic = 'login'
share: 0.15
---

# Login topic

## Profile

Password resets, single sign-on problems and locked accounts. About 15% of contacts in a
normal week (roughly 190 a week).

## Source column

`contacts.topic = 'login'`.

## Causal role

The most incident-sensitive topic: an authentication outage shows up here first and across
every channel at once.

## Key quirks

- The week of 2025-10-06 had about eight times the normal login volume
  (`login-outage-volume-spike`). Exclude that week from login baselines.
- FCR is about 70%, close to blended, even during the outage.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
