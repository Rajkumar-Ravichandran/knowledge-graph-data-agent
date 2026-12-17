---
id: agent-ranking-policy
title: Rules before ranking agents
type: analytical
last_verified: 2026-11-24
related: [agent-hub-model, agent_scorecard, significance-policy, simpsons-paradox-guard, agent-tenure-0-179d]
---

## Rule

Never publish a ranked list of agents unless every agent on it has:

1. at least 100 contacts in the window for FCR, transfer rate and AHT, and at least 50
   survey responses for CSAT;
2. at least 180 days of tenure at the start of the window (ramping agents are ranked
   separately or not at all);
3. a topic-adjusted rate next to the raw rate.

## Why

With about 55 contacts a month per agent, a raw monthly ranking mostly sorts agents by luck.
Bug contacts resolve about 30 points less often than how-to contacts, so an agent who drew
more bugs looks worse for reasons outside their control.

## How to apply

- Use a quarter as the default window (about 165 contacts per agent).
- Topic-adjusted FCR: for each agent, the sum over topics of (agent's FCR in the topic times
  the org-wide topic share). Report the gap between raw and adjusted.
- Present the bottom group as "below the team's confidence band", not as a numbered rank.
- Exclude agents with contacts before their hire date until the roster is fixed
  (`tenure-dates-precede-activity`).

## Source

- `src-cs-playbook` — customer success rules for account health and outreach.
- `src-ops-interviews` — operational meaning of agent performance measures.
