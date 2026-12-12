---
name: orchestration
description: Coordinator plus parallel subagent pattern for Tier 3 and Tier 4 work - multi-segment or multi-dimension reviews, RCA across several dimensions, business reviews with 3 or more independent sections. Use when the request says "across all segments", "full review", "deep dive", "in parallel", or when kg-resolver assigns tier 3 or 4.
---

# orchestration

## When to use

The resolver assigned Tier 3 or 4 **and** the work splits into three or more independent
sections (one per segment, dimension or metric), or the task is Tier 4. A Tier 3 question
with one or two sections stays single-agent but keeps the Tier 3 gates. Tier 1 and 2 are
always single-agent.

## Roles

- **Coordinator (you).** Owns the question, the resolution, the plan, the merge and the
  final deliverable. Does not do section-level analysis itself.
- **`analyst` subagents** (`agents/analyst.md`). Each owns one section and returns a written
  section, not raw data.
- **`specialist` subagent** (`agents/specialist.md`). Tier 4 only, after the Modeling Brief
  is confirmed.

## Steps

1. **Resolve once.** Run `kg-resolver`; every subagent reads the same
   `$SPA_SCRATCH/kg_resolution.md`. Subagents never resolve on their own.
2. **Plan.** Write `$SPA_SCRATCH/plan.md`: the question, the sections, which subagent owns
   each, the shared periods and filters, and the artifact path each must write.
3. **Tier 4 only: Modeling Brief.** Write `$SPA_SCRATCH/modeling_brief.md` (hypothesis,
   outcome metric, unit of analysis, comparison, method, assumptions and checks, decision
   rule). Show it to the user and wait for explicit confirmation.
4. **Dispatch in parallel.** Launch one `analyst` per section in a single batch. Each brief
   includes: the section scope, the path to `kg_resolution.md`, the periods, and its output
   path `$SPA_SCRATCH/sections/<section>.md`.
5. **L1 per artifact.** As each section arrives:

   ```bash
   spa judge "$SPA_SCRATCH/sections/<section>.md"
   ```

   A failing section goes back to its analyst with the judge output. Do not merge it.
6. **Specialist (Tier 4).** Dispatch with the confirmed brief and the relevant section
   artifacts. Its output goes to `$SPA_SCRATCH/sections/model.md` and is judged the same way.
7. **Merge.** Reconcile overlaps and contradictions (for example two sections claiming the
   same share of a change). Write the final deliverable to `$SPA_HOME/output/`.
8. **Final gate.** Score the L2 rubric from the `judge` skill, then run
   `spa judge <deliverable> --l2-review "$SPA_SCRATCH/judge_l2.md"` on the merged deliverable.
   This validates the L2 scorecard only after L1 passes.

## Scratch layout

```
$SPA_SCRATCH/
  kg_resolution.md
  plan.md
  modeling_brief.md        # Tier 4
  sections/<section>.md    # one per subagent
  sql/<section>_*.sql      # queries behind each section
```

## Do

- Give every subagent the same periods, filters and definitions.
- Keep subagent briefs self-contained; they do not see this conversation.
- Record in the final Method section which subagent produced which section.

## Don't

- Don't let subagents edit the KG or each other's artifacts.
- Don't merge a section that failed L1.
- Don't run a model before the user confirms the Modeling Brief.

## Output

A final deliverable in `output-format-spec` format, plus the path to the scratch directory
holding the plan, sections and queries.
