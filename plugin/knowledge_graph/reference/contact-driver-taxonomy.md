---
id: contact-driver-taxonomy
title: Contact driver taxonomy
type: reference
last_verified: 2026-11-24
related: [topic, topic-billing, topic-login, topic-bug, topic-how-to, topic-cancel, friction-bug-reports, friction-login-lockout]
reference_kind: taxonomy
---

## Purpose

Groups the five warehouse topics into the driver categories leadership uses ("why do
customers contact us?"), with the owning team and the typical resolution profile. Use it to
roll topic-level results up into a driver story, and to know which level of detail does
*not* exist in the warehouse.

## Content

| Driver (level 1) | Topic literal (level 2) | Typical sub-reasons (level 3, not in the warehouse) | Share of contacts | FCR | Owner |
|---|---|---|---|---|---|
| Account access | `login` | password reset, single sign-on, locked account, two-factor | about 15% | about 70% | Identity product team |
| Money | `billing` | invoice question, failed payment, refund, plan price | about 25% | about 74% | Finance operations |
| Product defects | `bug` | error message, data not syncing, integration failure | about 20% | about 53% | Engineering via tier2 |
| Product usage | `how_to` | setup, configuration, reporting, automation rules | about 30% | about 83% | Customer education |
| Retention | `cancel` | cancel, downgrade, pause, pricing objection | about 10% | about 59% | Customer success |

Shares exclude the login outage week (2025-10-06), which roughly doubles `login` for that
week.

- Level 3 sub-reasons are illustrative. The warehouse stores only the five topic literals;
  never filter on a sub-reason.
- Every contact has exactly one topic. There is no secondary topic.

## Maintenance

Updated when a topic literal is added to `contacts.topic` (the table node's `known_literals`
must change in the same pull request) or when ownership moves.
