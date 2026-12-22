# Domain: FCR uplift program

## What this domain covers

A FY2026 investment program to raise first-contact resolution on the two hardest topics
(`bug` and `cancel`) through rewritten knowledge articles, a bug-triage checklist and a
retention script. Questions are about the program's baseline, targets and measured impact.

## Route here when

- The question mentions the FCR uplift program, the "bug and cancel" initiative,
  knowledge-article refresh, program impact, or treatment and control groups.

## Do not route here when

- The question is about FCR in general or a vendor's FCR: use the core metric and vendor
  nodes.
- "ITT" with a target or scorecard cue means intention to target (`itt-method`), not this
  program's intent-to-treat analysis.

## Data availability

The baseline (2025 FCR by topic, team and vendor) is fully available. Program assignment
and launch dates are not in the warehouse yet; impact questions get "not available" plus the
measurement plan.

## Nodes

| Node | Type | Use it for |
|---|---|---|
| `program-fcr-uplift-charter` | business-context | Scope, baseline, targets, timeline |
| `program-fcr-uplift-measurement` | analytical | Intent-to-treat design and guardrails |
| `fcr_by_topic_quarter` | sql-pattern | The baseline query: FCR by topic and quarter |

## Related core nodes

`fcr_rate`, `topic-bug`, `topic-cancel`, `transfer_rate`, `program-impact-evaluation`,
`significance-before-narrative`, `TARGETS.md`.
