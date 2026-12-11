---
id: output-format-spec
title: Output format for analysis deliverables
type: analytical
last_verified: 2026-11-24
related: [significance-policy, rca-rate-mix]
---

## Rules

Every deliverable (an RCA, a business review, an ad-hoc analysis) is markdown with these
sections, in order. The L1 judge (`spa judge`) checks them.

1. `## Answer`: one to three sentences that answer the question. When the deliverable analyses
   a change in one metric, the first sentence is the headline
   `<metric id> went <up|down> from <baseline> to <current> ...`, or
   `<metric id> moved from <baseline> to <current> ...` when the change is not significant.
   The judge parses it and compares it with the analysis.
2. `## Evidence`: the numbers behind the answer, each traceable to a query or tool output.
3. `## Method`: the tables, filters and date ranges used.
4. `## Caveats`: data incidents, low volume, or anything that limits the conclusion.
5. `## Notes` (optional, before SIGNALS): narrative, context and recommendations.
6. `## SIGNALS`: machine-readable lines, one per claim:
   `SIGNAL | metric=<id> | segment=<id or all> | direction=<up|down|flat> | value=<number>`,
   with the value in the metric's own units and at least 3 significant digits (`0.668`, not `0.67`)

## Reports produced by `spa rca --out`

The computed sections (Answer, Evidence, Method, Caveats, SIGNALS) are locked: the evidence
file stores them and `spa judge` fails any edit, and nothing may precede `## Answer`. Put
narrative in `## Notes`. Notes are checked for ungrounded numbers, a contradicting direction,
a contradicting significance claim and invented `dim = slice` drivers, but they are prose:
the verdict flags them for L2 review.

Other deterministic report producers can use the same judge gate by writing a sibling
evidence JSON file with a `numbers` list and a `locked_sections` object containing the exact
`Answer`, `Evidence`, `Method`, `Caveats` and `SIGNALS` section bodies. Pass it with
`spa judge <report> --require-evidence`; edits to any locked section fail. This lets business
reviews and other deliverables use the same format without pretending they are RCA reports.

## Style

- Rates as percentages with one decimal (`71.9%`), minutes with one decimal.
- State the period and the comparison period every time.
- Never present a number that no query returned.
