---
id: agent-hub-model
title: How agent-level reporting works at Acme Support
type: business-context
last_verified: 2026-11-24
related: [agent, agents, team, vendor, agent-ranking-policy, agent_scorecard]
---

## Context

Team leads review their agents weekly on FCR, transfer rate and AHT, and monthly on CSAT.
Each lead owns agents from one team at one vendor; in the demo roster that gives nine
team-by-vendor groups, from 3 agents (`billing` at `partner_a`) to 38 (`tier1` in-house).

An agent handles about 55 contacts a month on average and gets about 10 survey responses a
month.

## Why it matters for analysis

- Weekly agent FCR rests on about 13 contacts: one contact moves it by almost eight
  points. Use a monthly window or longer for anything that ranks agents.
- Monthly agent CSAT rests on about 10 responses and is never reportable on its own; pool a
  quarter or report at team level.
- Team and vendor come from the current roster, so an agent who moved teams carries their
  history to the new team.

## Source

`src-ops-interviews`, `src-profiling`.
