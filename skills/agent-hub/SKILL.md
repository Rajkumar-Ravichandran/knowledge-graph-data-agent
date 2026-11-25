---
name: agent-hub
description: Routing layer for questions about individual support agents and their team leads - one agent's performance, a team lead's team, rankings, coaching lists, tenure cohorts. Use when a question names an agent id, a team lead, "my team", "top agents", "who needs coaching", "agents below target", or compares agents. Routes to the right metric, SQL and RCA skills with the people-level rules from knowledge_graph/domains/agent-hub.
---

# agent-hub

A routing layer, not an analysis method. It decides which sub-question type is being asked,
loads the people-level rules for that type, and hands off to `metrics`, `sql`, `rca` or
`stats`.

## When to use

The question is about people on the support floor: one agent, a team lead's team, a ranking
or a cohort of agents. Operation-wide metrics without a people angle go straight to `metrics`.

## Domain rules

Read `knowledge_graph/domains/agent-hub/` before answering. It holds the roster rules
(which agents count, how team membership is dated), the volume floors for agent-level metrics,
and the ranking policy. If the directory is missing, fall back to the `agents` table node and
apply the general rules below.

## Routing rules

| Type | Question shape | Route | Notes |
|---|---|---|---|
| AH-1 Individual | "How is agent A123 doing on FCR?" | `metrics` with an agent filter | Report the agent next to the team median, never alone |
| AH-2 Team | "How is the tier2 team doing?", "my team" | `metrics` by `team`, or by lead if the domain defines leads | "My team" needs the lead's identity; ask if it is not known |
| AH-3 Ranking | "Top 10 agents by CSAT", "who is below target" | `sql` with a ranking pattern | Apply the minimum volume per agent before ranking; show volume next to every rank |
| AH-4 Change | "Why did agent A123's AHT jump?" | `rca` scoped to the agent | Check topic and channel mix first; individual moves are usually mix |
| AH-5 Cohort | "How do new hires compare?" | `metrics` by tenure band | Tenure from `agents.hire_date`; bands from the domain node |

## People-level gates

1. **Resolver.** As for every data question (`kg-resolver`).
2. **Volume floor per person.** An agent below the metric's per-agent floor is listed as
   "insufficient volume", never ranked.
3. **Context, not verdicts.** Report numbers and comparisons. Do not label a person as a poor
   performer, recommend discipline, or speculate about causes outside the data.
4. **Least exposure.** Use agent ids, not names, in shared output. Return the smallest set of
   people the question needs.
5. **Roster snapshot caveat.** The `agents` table is a current snapshot: a historical team
   breakdown attributes past contacts to the agent's current team. Say so.

## Output

The standard output format, with every person-level row carrying its volume and the team
median for context.
