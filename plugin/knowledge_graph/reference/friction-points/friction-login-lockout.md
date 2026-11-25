---
id: friction-login-lockout
title: "I can't get into my account"
type: reference
last_verified: 2026-11-24
related: [contact-driver-taxonomy, topic-login, contact_volume, login-outage-volume-spike]
reference_kind: friction-point
---

## Purpose

Login problems block the customer's whole team from working, so they arrive urgently and on
every channel at once. In normal weeks they are routine; during an authentication incident
they swamp the queues.

## Signal in the data

`c.topic = 'login'`. Weekly volume against its trailing baseline
(`topic_volume_vs_baseline`) is the incident detector. Self-service password resets never
reach support and are not in the warehouse, so the baseline understates total login
friction.

## Size

FY2025 normal weeks: about 190 login contacts a week (about 15% of contacts), FCR about 70%.
Outage week of 2025-10-06: about 1,540 login contacts, roughly eight times normal
(`login-outage-volume-spike`).

## Owner and status

Identity product team. Proposed: a status banner on the sign-in page during incidents to
cut duplicate contacts; not yet measured.
