---
id: friction-bug-reports
title: "Something is broken and support can't fix it on the spot"
type: reference
last_verified: 2026-11-24
related: [contact-driver-taxonomy, topic-bug, fcr_rate, transfer_rate, program-fcr-uplift-charter]
reference_kind: friction-point
---

## Purpose

Customers reporting a defect usually need a second contact: the agent collects details,
escalates to tier2 or engineering, and the customer waits. It is the largest single source
of unresolved contacts and transfers, and the main target of the FCR uplift program.

## Signal in the data

`c.topic = 'bug'` with `c.resolved_first_contact = FALSE`, and `c.transferred = TRUE` as
the escalation marker. Engineering ticket status, time to fix and which feature broke are
not in the warehouse.

## Size

FY2025: about 1,250 bug contacts a month (about 20% of contacts). FCR about 53% against 71%
blended; transfer rate about 25% against 18%. Bug contacts are about a third of all
unresolved contacts (roughly 7,000 of 22,800).

## Owner and status

Engineering and tier2 support jointly. A triage checklist is part of the FY2026 FCR uplift
pilot (`program-fcr-uplift-charter`).
