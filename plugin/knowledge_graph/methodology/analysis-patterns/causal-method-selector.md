---
id: causal-method-selector
title: Choose a Tier 4 causal or statistical method
type: analysis-pattern
last_verified: 2026-11-25
analyzes: [fcr_rate, csat_rate, nps, aht_minutes, contact_volume, transfer_rate]
related:
  - causal-analysis-workflow
  - causal-dag
  - program-impact-evaluation
  - significance-policy
---

# Causal method selector

Use **before** you finalize `modeling_brief.md`. Pick one primary method; name backups if
assumptions fail.

## Decision tree

1. **Only asking “is the move real?”** (no treatment story) → `stats` (proportion or mean
   change, Wilson/bootstrap), not `causal`.
2. **One clear treatment start, treated vs untreated units, panel data** → difference-in-
   differences (`did_twfe`) or event study; check pre-trends first.
3. **Staggered treatment times** → `staggered_did` (never plain two-way FE on staggered
   adoption).
4. **Treatment strongly predicted by observables, no unmeasured confounding argued** →
   `psm_att` with balance diagnostics.
5. **Valid instrument available** (affects treatment, not outcome except through treatment) →
   `iv_2sls` with first-stage F.
6. **Many covariates, flexible heterogeneity** → `dml` (requires optional `stats` extra).

## Data grain (Acme demo)

| Question style | Prefer grain | Tables |
|---|---|---|
| Agent or vendor practice | agent × week | `contacts`, `agents` |
| Customer satisfaction | survey response | `surveys`, `customers` |
| Topic / outage | contact × day or week | `contacts` |

Aggregating away agents or vendors before a causal claim usually **hides** the effect.

## Minimum volume

Respect each metric's `min_volume` in its node. Below the floor, stop with “insufficient
volume” — do not fit a model.

## Write-back

After estimation, append a row to `causal-dag` → **Evidence Log** (see `contribute` skill). Stage
structural DAG edits; do not rewrite Known/Supported tables without review.