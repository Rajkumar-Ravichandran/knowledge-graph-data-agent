---
name: judge
description: Quality gate for analysis deliverables. L1 is a deterministic check via `spa judge` (required sections, metric values inside valid ranges, numbers grounded in tool output, SIGNALS lines well formed). L2 is a reviewer rubric for Tier 3 and 4 deliverables. Use before handing over any written analysis - "check this report", "is this ready", "review my RCA" - and automatically at the end of every Tier 2 to 4 task.
---

# judge

## When to use

- **L1:** every written deliverable and every subagent section, before it is shown or merged.
- **L2:** the final deliverable of Tier 3 and 4 work, after L1 passes.

## L1: deterministic gate

```bash
spa judge "$SPA_HOME/output/fcr_rca_2025-08.md"
spa judge "$SPA_SCRATCH/sections/vendor.md" --json
spa judge "$SPA_HOME/output/wbr.md" --evidence "$SPA_HOME/output/wbr.evidence.json" --require-evidence
```

L1 checks, at minimum:

- the sections from `output-format-spec` are present and in order (`## Answer`,
  `## Evidence`, `## Method`, `## Caveats`, `## SIGNALS`);
- every metric value is inside its KG `valid_range`;
- numbers in the text are grounded in tool output saved in the scratch directory;
- `SIGNAL | metric=... | segment=... | direction=... | value=...` lines parse and reference
  real KG ids.
- non-RCA reports can lock their computed sections in evidence JSON under `locked_sections`;
  include all five section bodies (`Answer`, `Evidence`, `Method`, `Caveats`, `SIGNALS`).
- optional `## Notes` stay editable; available evidence grounds their numbers, and the verdict
  flags the narrative for L2 review.

A non-zero exit means fail. Fix the deliverable and rerun. Do not hand over a failing
deliverable, and do not edit the judge or its thresholds to make it pass.

## L2: reviewer rubric

Score each dimension 1 to 5. Any score of 2 or lower is a fail; fix and rescore.

| Dimension | What a 5 looks like |
|---|---|
| Answers the question | The first section answers exactly what was asked, with a direction and size |
| Correctness | Definitions, filters and periods match `kg_resolution.md`; arithmetic checks out |
| Rigor | Significance tested before explanation; rate and mix separated; volume floors respected |
| Grounding | Every number traces to a saved query or tool result |
| Caveats | Data incidents, low volume and untested alternatives are stated |
| Clarity | A reader outside the team can act on it without asking a follow-up |

Write the L2 result to `$SPA_SCRATCH/judge_l2.md`, then have the CLI validate it after L1 passes:

```markdown
| Dimension | Score | Note |
|---|---|---|
| Answers the question | 4 | The opening states the measured direction and size. |
| Correctness | 4 | Filters and periods match the resolution artifact. |
| Rigor | 3 | Significance is checked before the driver explanation. |
| Grounding | 4 | Values trace to saved query results. |
| Caveats | 3 | The known data incident is disclosed. |
| Clarity | 4 | The conclusion is understandable without internal jargon. |

verdict: pass
fixes: []
```

Use `verdict: fail` with a score of 2 or lower and one or more actionable fixes, each on a
`- ` line after `fixes:`. For example:

```markdown
verdict: fail
fixes:
- Reconcile the reported rate with the saved query result.
```

Run both gates together after writing the scorecard:

```bash
spa judge "$SPA_HOME/output/fcr_rca_2025-08.md" \
  --l2-review "$SPA_SCRATCH/judge_l2.md"
```

The CLI checks that all six dimensions appear once, scores are integers from 1 to 5, notes are
present, and the verdict and fixes agree with the rubric threshold. The reviewer supplies the
scores and reasoning; the CLI does not infer or grade prose. If L1 fails, L2 is skipped.

## Do

- Run L1 on each subagent section before merging, and again on the merged result.
- Treat a warning as a question to answer in Caveats, not as noise.

## Don't

- Don't self-grade L2 with all 5s; justify every score in the Note column.
- Don't skip L1 because "the numbers are obviously right".

## Output

L1: the judge's pass or fail with reasons. L2: the validated rubric table and verdict.
