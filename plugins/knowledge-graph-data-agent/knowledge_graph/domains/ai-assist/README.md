# Domain: AI assist

## What this domain covers

The internal AI assist tool that suggests answers and knowledge articles to Acme's support
agents while they handle a contact. Questions are about adoption and whether it moves FCR and
AHT.

## Route here when

- The question mentions the agent assist tool, suggested replies, AI suggestions,
  "copilot", or adoption by agents.

## Do not route here when

- The question is about the AI reply add-on that customers buy for their own help desks
  (`addon-ai-assist`); that is a product question, not a support-operations one.

## Data availability

**Not in the demo warehouse.** There is no usage log, no flag for which contacts used the
tool and no rollout calendar. Any question about its impact must be answered "not available
in this warehouse", followed by what data would be needed (`ai-assist-evaluation-design`).
Do not approximate adoption with AHT or FCR trends: AHT is already falling from channel mix
(`aht-mix-shift-2025`).

## Nodes

| Node | Type | Use it for |
|---|---|---|
| `ai-assist-overview` | business-context | What the tool is, rollout plan, what success means |
| `ai-assist-evaluation-design` | analytical | How to measure impact once data exists |

## Related core nodes

`fcr_rate`, `aht_minutes`, `team`, `itt-method`, `program-impact-evaluation`,
`acronym-collisions` (ITT).
