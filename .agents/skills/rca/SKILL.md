---
name: rca
description: Root cause analysis for a metric move using rate/mix decomposition, with significance checked before any narrative. Use for "why did X change", "what's driving the drop", "root cause", "decompose", "bridge", "explain the increase or decline", "is this a vendor problem or a mix shift".
---

# rca

Method reference: `knowledge_graph/methodology/analysis-patterns/rca-rate-mix.md` and
`knowledge_graph/methodology/analytical/significance-policy.md`.

## When to use

A blended metric moved between two periods and someone wants to know why. RCA is Tier 3.
When it splits into three or more independent sections (for example one per segment), run
it under `orchestration`.

## Steps

1. **Resolve.** Run `kg-resolver`. Fix both periods explicitly (baseline and current, same
   length, same weekdays where possible).
2. **Is it real?** Apply `significance-policy` before saying anything about causes:
   - rates: two-proportion z-test, p < 0.05, both periods at or above `min_volume`;
   - means (AHT): Welch t-test on daily means, or compare with the prior eight weeks;
   - volume: more than 3 standard deviations from the prior eight-week mean.
   If the move is inside noise, report that and stop.
3. **Is it data?** Check `knowledge_graph/log/data-incidents/` and the daily row counts for
   both periods. Gaps and duplicates look like metric moves.
4. **Rate or mix?** Decompose across candidate dimensions:

   ```bash
   spa rca fcr_rate --baseline 2025-07-07:2025-07-20 --current 2025-08-04:2025-08-17
   spa rca aht_minutes --baseline 2025-01-06:2025-03-30 --current 2025-07-07:2025-09-28 --dims channel,topic
   ```

   For each dimension the output splits the total change into a **rate effect** (slices
   themselves changed) and a **mix effect** (volume shifted between slices), in metric
   units, with per-slice contributions.
5. **Localise.** Pick the dimension and slice that explain the largest share of the change.
   Drill one level down (for example vendor, then channel within that vendor) with
   `spa sql` if needed. Test the localised slice for significance too.
6. **Write up** using the output format below, then run `judge`.

## Do

- Report contributions in metric units (for example "-3.1 points of FCR") and as a share
  of the total change.
- Say explicitly when mix explains most of the move; it changes the recommended action.
- Keep the baseline and current definitions identical apart from the date range.

## Don't

- Don't explain a move before testing it.
- Don't blame a team or vendor before ruling out topic or channel mix.
- Don't report a slice below `min_volume` as a driver.
- Don't present numbers that no tool returned.

## Output

Save to `$SPA_HOME/output/<metric>_rca_<current-period>.md`:

```markdown
## Answer
<1-3 sentences: real or not, rate or mix, which slice, how much>

## Evidence
<table: dimension, rate effect, mix effect, top slice, contribution, share of change>
<significance: test, statistic, p-value, volumes>

## Method
<tables, mandatory filters, periods, dimensions tested>

## Caveats
<incidents, low-volume slices, untested dimensions>

## SIGNALS
SIGNAL | metric=fcr_rate | segment=outsourced | direction=down | value=-0.031
```
