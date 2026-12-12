---
name: stats
description: Statistical rigor beyond rate/mix decomposition - significance tests, confidence intervals, change detection, forecasting, correlation and regression. Use for "is this decline real?", "is the difference significant", "give me a confidence interval", "project FCR to month end", "forecast contact volume", "is this a spike", "are these two metrics correlated". Tier 4; a confirmed Modeling Brief is required before anything is fitted. For causal questions use the causal skill.
---

# stats

## When to use

- Deciding whether a move or a gap between segments is real (significance, intervals).
- Flagging a spike or a level shift in a daily or weekly series.
- Forecasting a metric to the end of a period.
- Correlation or regression between metrics, as description, not as a causal claim.

Not for: "did X cause Y" (use `causal`), or a plain rate/mix breakdown of a move (use `rca`).

## Gates

1. **Resolver.** `$SPA_SCRATCH/kg_resolution.md` exists for this question (`kg-resolver`).
   For tier 4, read the **Methodology (Tier 4)** section and open `causal-dag` before picking
   confounders.
2. **Modeling Brief, confirmed.** This is Tier 4 work. Before running any test that goes
   beyond a single two-proportion check inside an RCA, write `$SPA_SCRATCH/modeling_brief.md`
   (hypothesis, outcome metric, unit of analysis, comparison, method and why, assumptions and
   how they are checked, what result would change the conclusion). Show it to the user and
   wait for an explicit "yes". No confirmation, no model.
3. **Volume floor.** Every group must meet the metric's `min_volume` from its KG node.
   Below it, report "insufficient volume" and stop.
4. **Policy.** Follow `knowledge_graph/methodology/analytical/significance-policy.md` for
   alpha, multiple-comparison handling and wording.

## Causal DAG (before the brief)

1. Open `knowledge_graph/methodology/analytical/causal-dag.md` (or `spa kg show causal-dag`).
2. Copy the **Standard confounder set** for your outcome (FCR, CSAT/NPS, volume).
3. List each confounder in the brief with **include/exclude** and a one-line DAG reason
   (see `causal-analysis-workflow` step 1).
4. Follow **Mediator warnings** — never control for a mediator when the estimand is total
   effect unless the brief says so.

## Steps

1. Pull the inputs through the executor (`spa metric` or `spa sql`) with volumes, never rates
   alone. Save the SQL to `$SPA_SCRATCH/sql/`.
2. Check the data: gaps, known incidents in `knowledge_graph/log/data-incidents/`, outliers.
3. Run the method named in the confirmed brief. The library helpers:

   ```python
   from spa.analytics import stats

   stats.proportion_change(k_prior, n_prior, k_current, n_current,
                           direction="higher_better")   # rate metrics: is the move real, is it good
   stats.mean_change(...)                               # mean metrics such as AHT minutes
   stats.wow_change(weekly, "resolved", "contacts")     # week-over-week series
   stats.wilson_interval(k, n)                          # interval for one rate
   stats.bootstrap_diff_ci(a, b)                        # interval for a difference, any statistic
   stats.adjust_pvalues(p_values, method="holm")        # several comparisons
   stats.forecast_to_period_end(daily, "2025-08-31")    # month-end projection with an interval
   ```

   Spikes in a daily volume series: `volume_anomalies` in `spa.analytics.data_quality`.
   Take `direction` and `min_volume` from the metric's KG node.

   Run Python through the repository environment, or `"${CLAUDE_PLUGIN_ROOT}/scripts/spa-python"`
   in a plugin install. Heavier methods (forecasting models, regression) need the optional
   `stats` dependency group; if an import fails, say so instead of approximating.
4. Report effect size and interval, not only a p-value. With several comparisons, adjust as
   the significance policy says and state the adjustment.
5. Hand the result to the `specialist` subagent's output section or the deliverable, and run
   `spa judge` on the deliverable.

**DAG write-back (causal or quasi-causal Tier 4 only):** append one row to the **Evidence Log**
in `causal-dag` via a staged update (`contribute` skill). Do not edit Known/Supported tables
without human review.

## Output

A `## Method` paragraph naming the test, the groups and their volumes, alpha and any
adjustment; an `## Evidence` table with estimate, interval, p-value and n per group; a plain
sentence verdict ("the 3.1 point drop is significant at 5%" or "not distinguishable from
noise"); assumptions checked and any that failed under `## Caveats`.
