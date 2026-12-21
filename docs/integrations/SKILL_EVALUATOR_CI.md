# SkillEvaluator CI (NVIDIA trend)

Pilot workflow: [`.github/workflows/skillevaluator-sql.yml`](../../.github/workflows/skillevaluator-sql.yml) runs **tier-1** static checks on `skills/sql`, `skills/kg-resolver`, `skills/metrics`, `skills/warehouse`, `skills/stats`, `skills/viz`, `skills/rca`, `skills/judge`, and `skills/insights` (matrix).

## Why a pilot

The full `skills/` catalog (~24 skills) triggers **harness** warnings (Claude Code description budget) when validated as a batch. Static gates still matter per skill; we expand the matrix skill-by-skill once each folder passes locally.

## Local check

```bash
pip install skillevaluator
skillevaluator validate skills/sql --tiers 1
```

Trajectory and tool-output retention stay in [TraceBench](https://github.com/Rajkumar-Ravichandran/TraceBench) (`context-benchmark`, `context-pr-evidence`). See TraceBench [`integrations/SKILL_EVALUATOR.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILL_EVALUATOR.md).

## Expand

Copy the workflow with a new `paths` filter for each skill (e.g. `skills/kg-resolver/**`) after it passes `skillevaluator validate skills/<name> --tiers 1`.