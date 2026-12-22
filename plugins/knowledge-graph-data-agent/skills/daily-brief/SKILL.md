---
name: daily-brief
description: A short daily operations digest - yesterday's headline metrics against the trailing baseline, spikes and drops flagged by significance, new data incidents, and staged KG drafts waiting for review. Use for "daily brief", "morning summary", "what happened yesterday", "anything unusual today", or when a scheduler asks for the daily digest.
---

# daily-brief

## When to use

Once a day, on request or from a scheduler. It is a scan for anything that needs attention,
not an analysis; anything flagged gets a pointer to the skill that would investigate it.

## Gates

1. **Last complete day only.** Use the latest date fully loaded in every source table (check
   `MAX(date_column)` per table). If yesterday is incomplete, brief on the day before and say so.
2. **Flags need significance.** A metric is flagged only if it meets its volume floor and the
   move is significant against its trailing 28 days: `proportion_change` or `mean_change` in
   `spa.analytics.stats` for rates and means, `volume_anomalies` in
   `spa.analytics.data_quality` for contact volume.
3. **No narrative causes.** The brief says what moved, not why. Causes come from `rca`.
4. **Delivery.** Written to `$SPA_HOME/output/`. Sharing it in chat goes through the `slack`
   skill with its dry-run and confirmation gates.

## Steps

1. Run `kg-resolver` for the brief (Tier 2: several metrics, one day).
2. Pull each headline metric for the day and its trailing 28 days:

   ```bash
   spa metric contact_volume --start 2025-07-07 --end 2025-08-04 --grain day
   spa metric fcr_rate --start 2025-07-07 --end 2025-08-04 --grain day --format json
   ```

   Repeat for the other metrics in `knowledge_graph/core/metrics/`. Run them in parallel.
3. Apply the tests from gate 2 per metric; record the statistic, the verdict (respecting the
   metric's `direction`) and the volume.
4. List data incidents in `knowledge_graph/log/data-incidents/` touching the last 7 days.
5. List staged drafts awaiting review: `spa kg review list`.
6. Write the brief and run `spa judge` on it.

## Output

Five parts, short:

1. **Headline:** one sentence ("Quiet day" or "Two flags: transfer rate up, CSAT down").
2. **Metrics table:** metric, yesterday, 28-day mean, test statistic, volume, flag.
3. **Flags:** one line each with the suggested next step (`rca`, `voc`).
4. **Data notes:** incidents and incomplete loads.
5. **KG queue:** number of staged drafts and their ids.

Plus `## SIGNALS` lines for each flag.
