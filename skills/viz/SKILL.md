---
name: viz
description: Chart standards for any plot of support data - trend lines, segment comparisons, bridges, distributions. Use before writing any plotting code - "plot the trend", "chart FCR by vendor", "make a graph", "visualise the bridge", "add a chart to the review". Applies the neutral colour-blind-safe palette in config/palette.yaml and the volume-axis rule for rates.
---

# viz

## When to use

Any time you produce a chart, including charts embedded in a business review or a Slack
post. Load this skill before writing plotting code.

## Rules

1. **Palette.** Read colours from `config/palette.yaml`; never hard-code hex values. Use the
   `categorical` list in order for segments, `semantic` for good/bad/neutral, and `sequential`
   for heatmaps. The palette is colour-blind safe; do not add colours to it ad hoc.
2. **Direction-aware colour.** Use `semantic.good` and `semantic.bad` according to the
   metric's `direction` in its KG node (`higher_better` or `lower_better`), never by sign alone.
3. **Rates get a volume axis.** A rate chart (FCR, transfer rate, CSAT) shows the volume
   behind each point as light bars on a secondary axis, so low-volume points are visible.
   Points below the metric's `min_volume` are drawn hollow or omitted, and the caption says so.
4. **Label for a reader who skipped the text.** Title states metric, segment and period; axis
   labels carry units (percent with one decimal, minutes with one decimal); the source table is
   in a footnote.
5. **Mark known data incidents.** Shade date ranges listed in
   `knowledge_graph/log/data-incidents/` and label them.
6. **Weekends.** Shade weekends on daily charts when the operation runs a reduced weekend
   schedule.
7. **Numbers come from tool results.** Plot only data returned by `spa metric`, `spa sql` or
   `spa rca`.

## Steps

1. Get the data from the executor and keep the volumes.
2. Load the palette:

   ```python
   import yaml
   palette = yaml.safe_load(open("config/palette.yaml"))
   ```

   In a plugin install the file is `"${CLAUDE_PLUGIN_ROOT}/config/palette.yaml"`.
3. Plot with matplotlib (or the plotting library already in use), applying the rules above.
4. Save as PNG (150 dpi) to `$SPA_HOME/output/` with a descriptive file name, never into the
   repository.

## Output

The image path, a one-line caption that states the takeaway, and the SQL or command that
produced the data.
