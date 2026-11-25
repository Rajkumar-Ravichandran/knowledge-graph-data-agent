---
id: account-health-score
title: Support-side account health score
type: business-context
last_verified: 2026-11-24
related: [customer, customers, topic-cancel, account_contact_intensity, proactive-success-playbook]
---

## Context

The customer-success team scores each account monthly from its last 90 days of support
activity. Higher is worse (more risk). Inputs, all from the demo warehouse:

| Signal | Points | Rule |
|---|---|---|
| Any cancellation contact | 40 | `topic = 'cancel'` at least once |
| Unresolved contacts | 10 each, up to 30 | `resolved_first_contact = FALSE` |
| Contact intensity | 20 | at least 6 contacts (about twice the 90-day average of 2.4) |
| Dissatisfied survey | 10 | any `csat_score <= 2` |

Bands: 0-29 healthy, 30-59 watch, 60 or more at risk.

## Why it matters for analysis

- The score is a support-side signal only. It has never been validated against churn,
  because churn is not in the warehouse. Present it as "support risk", not "churn risk".
- Points come from counts, so accounts with more contacts score higher almost by design.
  Compare accounts of the same plan tier.
- An account can be "at risk" from one cancellation contact that was a question about
  pricing, not intent to leave. Read the contacts before outreach.

## Source

`src-cs-playbook` in `SOURCES.md`.
