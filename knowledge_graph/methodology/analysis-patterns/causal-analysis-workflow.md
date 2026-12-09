---
id: causal-analysis-workflow
title: Tier 4 causal analysis workflow
type: analysis-pattern
last_verified: 2026-11-25
analyzes: [fcr_rate, csat_rate, nps, aht_minutes, contact_volume, transfer_rate]
related:
  - causal-dag
  - causal-method-selector
  - output-format-spec
  - significance-policy
---

# Tier 4 causal workflow

End-to-end sequence for “did X cause Y?” on Acme demo data. Pair with skills `stats` /
`causal` and subagent `specialist`.

## Prerequisites

- `spa kg resolve` → tier 4, correct metric and window
- Read `methodology/analytical/causal-dag.md` for confounders and mediator warnings
- Optional `stats` / `causal-ml` extras installed (`pip install -e '.[stats]'`)

## Steps

| Step | Action | Artifact |
|---|---|---|
| 0 | Method: `causal-method-selector` | Brief section “Method” |
| 1 | **Model:** sketch treatment, outcome, confounders from DAG | `modeling_brief.md` + user confirmation |
| 2 | **Pull:** panel or cohort SQL via `spa sql` / `spa metric` | `$SPA_SCRATCH/sql/*.sql` |
| 3 | **Design check:** pre-trends, balance, volume floors | plots or tables in brief |
| 4 | **Estimate:** only after `ModelingBrief.confirm()` | Python / `spa.analytics.causal` |
| 5 | **Sensitivity:** RV, E-value, or pre-trend leads as named in brief | Section in deliverable |
| 6 | **Write:** `output-format-spec` sections | `$SPA_HOME/output/...` |
| 7 | **Judge:** `spa judge` L1; Tier 3+ merged docs L2 if applicable | PASS required |
| 8 | **DAG write-back:** append **Evidence Log** row only | staged structural edits via `contribute` |

## Identification checklist (brief must answer)

- What is the **estimand** (ATE, ATT, direct vs total)?
- What **assumption** identifies it (parallel trends, unconfoundedness, exclusion)?
- What would **falsify** the claim (failed pre-trend, placebo, negative control)?
- Which **DAG paths** justify each confounder in W?

## What this template does not ship

- **DoWhy** refutation graphs (optional future). Sensitivity uses `robustness_value` /
  `e_value` in `spa.analytics.causal`.
- **Granger/VAR** automation on warehouse pulls — use `stats` descriptive tests or extend
  locally if you add time-series helpers.

For correlation-only questions, stay in `stats` and avoid causal language.