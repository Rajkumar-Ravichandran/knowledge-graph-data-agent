---
id: ai-assist-evaluation-design
title: How to evaluate AI assist once usage data exists
type: analytical
last_verified: 2026-11-24
related: [ai-assist-overview, program-impact-evaluation, significance-before-narrative, rate-mix-method, simpsons-paradox-guard]
---

## Rule

Estimate the tool's effect by comparing groups that got it with groups that did not yet,
over the same weeks. Never use a before/after comparison of the whole organisation.

## Why

The org-wide before/after picks up everything else that changed: channel mix (already
lowering AHT), seasonality, vendor incidents. A staggered rollout gives a control group for
free.

## How to apply

1. **Data needed first:** rollout date per team and vendor; a per-contact flag for whether a
   suggestion was shown and whether it was used. Until these exist, answer "not available".
2. **Primary estimate:** difference-in-differences on weekly FCR for chat and email, with
   team-by-vendor groups as units and rollout month as treatment start. Analyse by the group
   the rollout assigned, whether or not agents used the tool (intent-to-treat; not to be
   confused with intention to target, see `acronym-collisions`).
3. **Checks:** pre-period trends parallel for at least eight weeks; topic and channel mix
   stable within groups (`rate-mix-method`); no vendor incident overlapping the first weeks.
4. **Report** the effect with a confidence interval, before any narrative
   (`significance-before-narrative`).

## Source

- `src-program-office` — AI-assist program scope and success criteria.
- `src-survey-vendor` — survey questions and response scales.
