---
name: metrics
description: Look up a metric's definition (formula, source table, unit, direction, valid range, minimum volume) or pull its value by period, segment or dimension. Use instead of general knowledge for any named metric, even familiar ones - "what is FCR", "how is AHT defined", "CSAT last month", "transfer rate by vendor", "NPS for enterprise", "contact volume trend".
---

# metrics

Metric definitions live in `knowledge_graph/core/metrics/`. There is no hard-coded
registry; the KG nodes are the registry. Demo metrics: `contact_volume`, `fcr_rate`,
`transfer_rate`, `aht_minutes`, `csat_rate`, `nps`.

## When to use

- **Definition questions:** read the node and answer from it. No resolver artifact needed.
- **Value questions:** run `kg-resolver` first, then `spa metric`.

## Steps

1. **Find the metric** by `id` or `aliases`:

   ```bash
   grep -rliw "<term>" knowledge_graph/core/metrics/
   ```

2. **For a definition**, report: title, formula (numerator / denominator), source table,
   unit, direction, valid and typical range, minimum volume, date column, and every caveat.
3. **For a value**, run:

   ```bash
   spa metric fcr_rate --start 2025-08-01 --end 2025-08-31
   spa metric fcr_rate --start 2025-08-01 --end 2025-08-31 --by vendor
   spa metric csat_rate --start 2025-06-01 --end 2025-11-30 --grain week --segment enterprise
   ```

   `--by` takes a dimension id, `--segment` a segment id, `--grain` one of day, week, month.
4. **Check the result.** Values outside `valid_range` mean a bug in the query or the data.
   Values outside `typical_range` deserve a note. Slices below `min_volume` are reported as
   "insufficient volume".
5. **Check incidents** for the period (`knowledge_graph/log/data-incidents/`).

## Do

- State the period, the filters and the table with every value.
- Interpret direction correctly: `lower_better` for `aht_minutes` and `transfer_rate`.
- Note that survey metrics (`csat_rate`, `nps`) are dated by response date and cover a
  sample of contacts.

## Don't

- Don't define a metric from industry convention when the KG node says otherwise.
- Don't compare a metric across periods without the volumes behind it.
- Don't call a change a trend without the `significance-policy` check.

## Output

Definition: a short block with the fields in step 2. Value: a one-line answer plus a
small table (period, slice, value, volume).
