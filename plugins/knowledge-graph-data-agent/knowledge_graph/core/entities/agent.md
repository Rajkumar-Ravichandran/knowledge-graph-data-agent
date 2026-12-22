---
id: agent
title: Agent (a support person, in-house or at a partner)
type: entity
last_verified: 2026-11-24
related: [agents, contacts, team, vendor, vendor-model, agent-hub-model, tenure-dates-precede-activity]
primary_table: agents
key: agent_id
---

# Agent

## Definition

One support person. Every agent belongs to exactly one team (`tier1`, `tier2`, `billing`)
and one employer (`inhouse`, `partner_a`, `partner_b`).

## Identifiers

- `agents.agent_id`: primary key; 120 agents in the demo roster.
- `contacts.agent_id`: the agent who handled the contact.

## Attached metrics

Any `contacts` metric can be cut by agent, team or vendor through the join
`c.agent_id = a.agent_id`. Survey metrics attach through `contacts`.

## Key quirks

- The roster is a current snapshot. Team and vendor are today's values, not the values at
  the time of the contact; a transfer between teams rewrites history.
- 16 agents have a `hire_date` in 2025 but handled contacts before it (see the
  `tenure-dates-precede-activity` incident). Agent tenure at the contact can be negative.
- Individual agents handle about 55 contacts a month on average, so agent-level monthly survey metrics
  are almost always below minimum volume.

## Source

- `src-generator` — entity keys and table relationships are defined by the synthetic warehouse generator.
