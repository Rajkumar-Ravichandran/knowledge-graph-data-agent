# SkillEvaluator CI (NVIDIA trend)

Pilot workflow: [`.github/workflows/skillevaluator-sql.yml`](../../.github/workflows/skillevaluator-sql.yml) runs **tier-1** static checks on every packaged `skills/` folder in the matrix (25 skills after the full-catalog expansion). Add more only after local `skillevaluator validate skills/<name> --tiers 1` passes.

## Why a pilot

The full `skills/` catalog (~24 skills) triggers **harness** warnings (Claude Code description budget) when validated as a batch. Static gates still matter per skill; we expand the matrix skill-by-skill once each folder passes locally.

## Local check

```bash
pip install skillevaluator
skillevaluator validate skills/sql --tiers 1
```

Trajectory and tool-output retention stay in [TraceBench](https://github.com/Rajkumar-Ravichandran/TraceBench) (`context-benchmark`, `context-pr-evidence`). Failed tier-1 rollups → portable JSON → TraceBench `skillevaluator-discover-import` ([`SKILLEVALUATOR_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILLEVALUATOR_DISCOVER.md)).

After CI matrix runs, merge per-skill outcomes into [`examples/skillevaluator/discover-rows-sketch.json`](../examples/skillevaluator/discover-rows-sketch.json) shape, then:

```bash
.venv/bin/python eval/build_skillevaluator_discover_summary.py \
  --run-id kga-skills-tier1-ci \
  --rows /tmp/skillevaluator-discover-rows.json \
  --out /tmp/skillevaluator-portable.json
tracebench skillevaluator-discover-import /tmp/skillevaluator-portable.json --json-out /tmp/discover.json
```

See TraceBench [`integrations/SKILL_EVALUATOR.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILL_EVALUATOR.md).

## Expand

Copy the workflow with a new `paths` filter for each skill (e.g. `skills/kg-resolver/**`) after it passes `skillevaluator validate skills/<name> --tiers 1`.