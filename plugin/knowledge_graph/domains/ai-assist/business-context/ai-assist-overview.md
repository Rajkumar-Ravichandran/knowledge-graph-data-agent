---
id: ai-assist-overview
title: The agent-facing AI assist tool
type: business-context
last_verified: 2026-11-24
related: [ai-assist-evaluation-design, addon-ai-assist, fcr_rate, aht_minutes, team]
---

## Context

AI assist shows the agent a suggested reply and the two most relevant knowledge articles
while a chat or email contact is open. Phone support is out of scope for the first release.

Planned rollout (fictional): in-house `tier1` first, then `tier2`, then the partners, one
group per month, starting after FY2025. Success means FCR up at least two points on chat and
email with no rise in transfer rate; AHT is a secondary measure.

## Why it matters for analysis

- Nothing in the demo warehouse records tool use, so no 2025 change can be attributed to it.
- The staggered rollout by team is a natural design for a difference-in-differences
  evaluation, provided the rollout dates are recorded (`ai-assist-evaluation-design`).
- AHT is a poor primary measure: agents may take longer while reading suggestions in the
  first weeks, and the channel mix is already pulling blended AHT down.

## Source

`src-program-office` in `SOURCES.md`.
