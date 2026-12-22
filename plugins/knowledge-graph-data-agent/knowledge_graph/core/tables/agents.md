---
id: agents
title: Agents (one row per support agent)
type: table
last_verified: 2026-11-24
related: [contacts, vendor, team, outsourced]
full_name: agents
alias: a
grain: one row per agent_id
date_column: hire_date
freshness_column: none   # dimension: its dates stop moving, so freshness is not tracked
refresh: weekly
columns:
  agent_id: Primary key.
  team: tier1, tier2 or billing.
  vendor: inhouse, partner_a or partner_b (outsourcing partner that employs the agent).
  hire_date: Date the agent started (DATE).
known_literals:
  team: [tier1, tier2, billing]
  vendor: [inhouse, partner_a, partner_b]
joins:
  - table: contacts
    condition: c.agent_id = a.agent_id
---

## Purpose

Agent roster. Join to `contacts` to break performance down by team or vendor.

## Caveats

- The roster is a current snapshot: an agent who changed teams shows only the latest team.

## Source

- `src-generator` — table structure, columns and synthetic records are generated here.
