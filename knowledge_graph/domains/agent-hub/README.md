# Domain: agent hub

## What this domain covers

The view team leads and workforce managers use: performance of individual agents, teams and
vendors, and who needs coaching. It turns the contact-level scorecard into fair agent-level
comparisons.

## Route here when

- The question names an agent, a team lead, "coaching", "scorecard by agent", "top/bottom
  performers", or ranks people.
- The question compares agent tenure bands.

## Do not route here when

- The question is about a vendor as a whole: use the core vendor nodes and
  `vendor-performance-review`.
- The question is about customers or accounts: see `domains/account-health`.

## Data availability

Agent id, team, vendor and hire date are in `agents`; every contact metric can be cut by
agent. There are no agent names, schedules, occupancy, adherence or QA evaluation scores:
answer those as "not available in this warehouse".

## Nodes

| Node | Type | Use it for |
|---|---|---|
| `agent-hub-model` | business-context | How agent-level reporting works and what it can show |
| `agent-ranking-policy` | analytical | Minimum volume, tenure and mix rules before ranking anyone |
| `agent_scorecard` | sql-pattern | Per-agent FCR, transfer rate and AHT with a volume floor |

## Related core nodes

`agent`, `agents`, `team`, `vendor`, `fcr_rate`, `aht_minutes`, `transfer_rate`,
`agent-tenure-0-179d`, `tenure-dates-precede-activity`, `simpsons-paradox-guard`.
