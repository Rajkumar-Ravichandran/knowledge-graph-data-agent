---
id: support-model
title: How contacts are routed and handled
type: business-context
last_verified: 2026-11-24
related: [team, vendor, vendor-model, channel, topic, transfer_rate, agent]
---

## Context

- **Teams.** `tier1` agents (about 57% of the roster) take first contact on every topic.
  `tier2` (about 27%) take escalations and complex bugs. `billing` (about 17%) specialise in
  invoices and refunds.
- **Routing.** In the demo warehouse every contact goes to whichever agent is free. Topic,
  channel and vendor are therefore independent: each team and vendor sees the same mix in
  expectation. Real operations route by skill, which breaks this independence.
- **Transfers.** A transfer moves the contact to another queue but keeps one `contact_id`.
  The handling agent on the row is the first agent, not the one who resolved it.
- **Channels.** Phone, chat and email are staffed from the same pool.

## Why it matters for analysis

- Because routing is random, a vendor or team gap that survives a topic-mix check is a real
  performance difference here. With skill-based routing you would need to control for topic.
- Billing-topic contacts are mostly handled by tier1, not by the billing team; see
  `acronym-collisions`.
- Transfer rate is attributed to the first agent, which penalises front-line teams.

## Source

`src-generator` (routing is uniform over agents); `src-ops-interviews` for the real-world
contrast.
