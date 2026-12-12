---
name: business-review
description: Produce the weekly or monthly business review - every headline metric for the last completed period against target, with intention-to-target (ITT) bands, movers and commentary - and optionally fill a slide or document template. Use for "run the weekly review", "WBR", "MBR", "fill the review deck", "how did we do against target last week", "business review for August". Dry run is the default; writing into a deck or document needs explicit confirmation.
---

# business-review

## When to use

A recurring performance review across the headline metrics, compared with targets and the
prior period. For a single metric, use `metrics`; for "why did it move", hand off to `rca`.

## Gates

1. **Completed periods only.** Weeks run Sunday to Saturday and months are calendar months
   unless the KG says otherwise. Never report a period that has not ended; if the user asks for
   "this week", report the last completed week and say so.
2. **Freshness.** Check the latest date in each source table (`spa sql "SELECT MAX(...)"`
   with the table's mandatory filters). If the period is not fully loaded, or a survey metric
   is still inside its response lag (survey answers arrive up to 3 days after the contact),
   mark that metric "provisional" or hold it.
3. **Known incidents.** Check `knowledge_graph/log/data-incidents/` for the period and note
   any overlap.
4. **Targets come from the KG.** Read targets and ITT bands from `knowledge_graph/TARGETS.md`.
   Never invent or remember a target. A metric with no target is reported without a status.
5. **Dry run by default.** Produce the review as markdown in `$SPA_HOME/output/` first.
   Writing into a deck, sheet or document happens only after the user has seen the dry-run
   output and explicitly confirms the destination.
6. **Judge.** Score the L2 rubric in the `judge` skill, then run
   `spa judge <review> --l2-review "$SPA_SCRATCH/judge_l2.md"` before the review is shown or
   written anywhere.

## Steps

1. Resolve the period and run `kg-resolver` for the review (Tier 3).
2. Pull each headline metric for the period and the comparison period:

   ```bash
   spa metric fcr_rate --start 2025-08-04 --end 2025-08-10
   spa metric fcr_rate --start 2025-08-04 --end 2025-08-10 --by vendor
   ```

   Repeat for `contact_volume`, `aht_minutes`, `transfer_rate`, `csat_rate` and `nps` (the
   metric ids in `knowledge_graph/core/metrics/`). Run independent pulls in parallel; for three
   or more sections use the `orchestration` skill.
3. Classify each metric against its ITT band (on track, at risk, off track), respecting the
   metric's `direction`. The logic lives in `spa.analytics.business_review` (`load_targets`,
   `compute_itt`, `itt_band`, `build_business_review`, `review_to_markdown`); completed-week
   helpers (`last_completed_week`, `is_complete_week`) are in `spa.analytics.data_utils`, on
   the weeks defined once in `spa.periods`. Volume plans are monthly: compare a
   week with `count_target_for_window` (the month's plan prorated by day), never with the
   whole month's plan. `spa metric --grain` clips to complete periods (or use
   `--partial-periods` and compare per day with `days_in_period`).
4. For each off-track metric or any significant move (check with `stats`), run `spa rca` and
   take the top drivers into the commentary.
5. Write the review in the output format. Keep `## Notes` optional and before `## SIGNALS`;
   use it for recommendations or context that is not a computed section.
6. Create a sibling evidence JSON file for L1. Its `numbers` list must contain numeric values
   from the saved query/tool results. Its `locked_sections` object must contain the exact body
   text of all five computed sections: `Answer`, `Evidence`, `Method`, `Caveats`, and `SIGNALS`.
   Do not include `Notes` in the lock. Save it as `<report-stem>.evidence.json`, then run:

   ```bash
   spa judge "$SPA_HOME/output/wbr.md" --evidence "$SPA_HOME/output/wbr.evidence.json" --require-evidence
   ```

   The judge checks report numbers against the supplied query results and rejects edits to any
   locked section. If the report changes, regenerate the sidecar from the new analysis outputs;
   never adjust it just to make a failing report pass.
7. Optional template fill: show the user which placeholders will be replaced with which values,
   get confirmation, then write.

## Output

`## Answer` (two or three sentences: overall status and the biggest mover), `## Evidence` (a
table: metric, period value, prior value, change, target, ITT status, volume), `## Method`
(periods, tables, filters), `## Caveats` (provisional metrics, incidents, low volume),
`## Notes` (optional) and `## SIGNALS`. Rates as percentages with one decimal; minutes with
one decimal.
