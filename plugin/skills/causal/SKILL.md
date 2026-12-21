---
name: causal
description: Estimate treatment effects on support metrics (DiD, event study, IV) with a user-confirmed modeling brief and mandatory sensitivity checks. Tier 4 causal work; not for simple RCA or one-off significance tests. Triggers include "estimate launch impact on FCR" and "did the policy change cause the drop".
---

# causal

## When to use

The question asks what happened *because of* something: a launch, a policy, a vendor
change, a staffing program. If the user only needs "what moved and where", use `rca`. If they
need "is this difference real", use `stats`.

## Gates

1. **Resolver.** Run `kg-resolver` first. The scratch kg resolution output must cover the
   outcome metric, the treatment definition and the comparison group.
2. **Modeling Brief (human confirmation required).** Draft the modeling brief in SPA scratch
   before any estimation and show it to the user. The brief must state: treatment and start
   date per unit, control group and comparability, identifying assumption (parallel trends,
   no anticipation, valid instrument, unconfoundedness), estimator, and sensitivity check.
   Pause for explicit user approval in chat before fitting or confirming any brief.
3. **Design check before estimation.** Plot or tabulate pre-period trends for treated and
   control units. If they diverge, say so and propose a different design rather than
   proceeding.
4. **Sensitivity is mandatory.** No effect is reported without the sensitivity check named
   in the brief.
5. **Causal DAG.** Read `causal-dag`, then `causal-method-selector`, before locking the brief.
   Confounders must cite a DAG path; mediators must follow the warning block in the DAG node.

## Choosing a method

- Panel with one treatment date: difference in differences with unit and time fixed effects.
- Dynamics around treatment: event study (leads for pre-trends, lags for post effects).
- Staggered adoption: staggered DiD robust to heterogeneous timing (not plain two-way FE).
- Selection on observables: propensity score matching or weighting with balance checks.
- Instrument satisfies exclusion: IV / 2SLS with first-stage strength reported.
- Many confounders: double machine learning when the optional stats dependency is available.

Sensitivity: for DiD and event studies, report how large a parallel-trends violation would
overturn the result; for selection-on-observables designs, report E-values or robustness
values as appropriate.

## Steps

1. Build the panel (unit by period, with treatment flag and volume) through the executor
   (`spa sql`), using the resolution's tables and mandatory filters. Save the SQL.
2. Run the design check (gate 3).
3. Fit the estimator from the user-approved brief using the spa analytics causal helpers
   (ModelingBrief, did_twfe, event_study, staggered_did as named in the brief).
   Show the brief markdown to the user and obtain explicit chat approval before fitting. If a
   method or dependency is missing, stop and say which.
4. Run the sensitivity check (`robustness_value` for regression-style estimates, `e_value` or
   `e_value_from_smd` for selection-on-observables designs, the event-study leads for
   pre-trends). Report where the conclusion flips.
5. Write the section and run `spa judge` on the deliverable.
6. **Evidence log:** append a row under `causal-dag` / Evidence Log with effect, diagnostics
   (RV / E-value / pre-trend), and confidence update. Structural DAG changes go through
   `contribute`, not direct edits.

## Output

`## Answer` with the effect, its interval and the unit ("FCR fell 2.4 points, 95% CI 1.1 to
3.7, for partner_b agents after the change"); `## Method` with design, estimator, treated and
control counts, periods and assumptions; `## Evidence` with the estimate table and the
pre-trend check; `## Caveats` with the sensitivity result and anything the design cannot rule
out. When the sensitivity check shows a fragile result, describe uncertainty instead of
   claiming certainty.
