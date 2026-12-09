---
name: causal
description: Estimate the causal effect of a change, program or intervention on a support metric, as opposed to correlation or rate/mix decomposition. Use for "did the routing change cause the FCR drop", "what was the effect of the new vendor on AHT", "estimate the impact of X", "difference in differences", "event study", "treatment effect". Tier 4; requires a confirmed Modeling Brief and a sensitivity analysis before any conclusion.
---

# causal

## When to use

The question asks what happened *because of* something: a launch, a policy, a vendor
change, a staffing program. If the user only needs "what moved and where", use `rca`. If they
need "is this difference real", use `stats`.

## Gates

1. **Resolver.** `$SPA_SCRATCH/kg_resolution.md` exists and covers the outcome metric, the
   treatment definition and the comparison group.
2. **Modeling Brief, confirmed by the user.** Write `$SPA_SCRATCH/modeling_brief.md` before
   any estimation. For causal work it must also state: the treatment and its start date per
   unit, the control group and why it is comparable, the identifying assumption (parallel
   trends, no anticipation, valid instrument, unconfoundedness), the estimator, and the
   sensitivity check. Wait for an explicit confirmation. No confirmation, no model.
3. **Design check before estimation.** Plot or tabulate pre-period trends for treated and
   control units. If they diverge, say so and propose a different design rather than
   proceeding.
4. **Sensitivity is mandatory.** No effect is reported without the sensitivity check named
   in the brief.
5. **Causal DAG.** Read `causal-dag`, then `causal-method-selector`, before locking the brief.
   Confounders must cite a DAG path; mediators must follow the warning block in the DAG node.

## Choosing a method

| Situation | Method |
|---|---|
| One treatment date, treated and untreated groups, panel data | Difference in differences with unit and time fixed effects |
| Effect over time around the treatment | Event study (leads test for pre-trends, lags show dynamics) |
| Units treated at different dates | Staggered DiD estimator robust to heterogeneous timing; never plain two-way fixed effects |
| Treatment assigned by observable characteristics | Propensity score matching or weighting, with balance checks |
| A variable shifts treatment but not the outcome directly | Instrumental variables (2SLS), with first-stage strength reported |
| Many confounders, heterogeneous effects of interest | Double machine learning (optional dependency) |

Sensitivity: for DiD and event studies, show how large a violation of parallel trends would
overturn the result; for selection-on-observables designs, report how strong an unobserved
confounder would have to be to explain the effect away.

See `knowledge_graph/methodology/analysis-patterns/causal-analysis-workflow.md` for the full
step table (model → pull → design check → estimate → sensitivity → judge → evidence log).

## Steps

1. Build the panel (unit by period, with treatment flag and volume) through the executor
   (`spa sql`), using the resolution's tables and mandatory filters. Save the SQL.
2. Run the design check (gate 3).
3. Fit the estimator from the confirmed brief. The library enforces the gate in code: every
   estimator takes a `ModelingBrief` and refuses to run until it is confirmed and names the
   same method.

   ```python
   from spa.analytics.causal import ModelingBrief, did_twfe, event_study, staggered_did

   brief = ModelingBrief(question="...", estimand="ATT", method="did",
                         treatment="treated", outcome="fcr_rate", unit="agent_id", time="week",
                         assumptions=["parallel trends", "no anticipation"])
   print(brief.to_markdown())        # show this to the user
   brief.confirm(by="<the user who confirmed>")   # only after an explicit yes
   ```

   Methods: `did_twfe`, `event_study`, `staggered_did`, `psm_att`, `iv_2sls`, and `dml`
   (needs the optional `stats` dependency group). Run Python through the repository
   environment, or `"${CLAUDE_PLUGIN_ROOT}/scripts/spa-python"` in a plugin install. If a
   method or dependency is missing, stop and say which.
4. Run the sensitivity check (`robustness_value` for regression-style estimates, `e_value` or
   `e_value_from_smd` for selection-on-observables designs, the event-study leads for
   pre-trends). Report where the conclusion flips.
5. Write the section and run `spa judge` on the deliverable.
6. **Evidence log:** append a row under `causal-dag` → Evidence Log with effect, diagnostics
   (RV / E-value / pre-trend), and confidence update. Structural DAG changes go through
   `contribute`, not direct edits.

## Output

`## Answer` with the effect, its interval and the unit ("FCR fell 2.4 points, 95% CI 1.1 to
3.7, for partner_b agents after the change"); `## Method` with design, estimator, treated and
control counts, periods and assumptions; `## Evidence` with the estimate table and the
pre-trend check; `## Caveats` with the sensitivity result and anything the design cannot rule
out. Never write "caused" when the sensitivity check shows the result is fragile.
