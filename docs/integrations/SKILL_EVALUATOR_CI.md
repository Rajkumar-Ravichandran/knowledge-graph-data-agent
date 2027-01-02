# SkillEvaluator local evaluation (NVIDIA trend)

Run the catalog and tier-1 checks locally. This repository has no hosted workflows.

| Step | Component | Purpose |
|------|-----------|---------|
| Catalog gate | `eval/skillevaluator_catalog.py` | `skills/` (25 folders) matches `TIER1_SKILL_IDS` |
| Per-skill validate | `skillevaluator validate skills/<name> --tiers 1` | Real tier-1 static + harness gates per skill |
| Rows | `eval/run_skillevaluator_tier1_matrix.py` | Native JSON → portable `skill_results[]` |
| Portable summary | `eval/build_skillevaluator_discover_summary.py` | TraceBench schema_version 1 rollup |
| Discover import | `eval/compose_skillevaluator_discover.py` | Optional `tracebench skillevaluator-discover-import` |

## Local commands

```bash
# SkillEvaluator 1.5.0 supports Python 3.12–3.14. Install it as a separate CLI tool;
# keep the KGA project environment on Python 3.15.
uv tool install --python 3.12 'skillevaluator==1.5.0'
skillevaluator validate skills/sql --tiers 1

# Full catalog (slow — ~25 × tier-1 runtime):
python eval/run_skillevaluator_tier1_matrix.py --check-catalog --out /tmp/rows.json

# Fast CI-shaped dry-run + TraceBench discover compose (make check):
make skillevaluator-compose
```

Trajectory and tool-output retention stay in [TraceBench](https://github.com/Rajkumar-Ravichandran/TraceBench) (`context-benchmark`, `context-pr-evidence`). Failed tier-1 rollups feed [`SKILLEVALUATOR_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILLEVALUATOR_DISCOVER.md). Same rows as AutoFA-style cards: hub [`AUTOFA_DISCOVER_COMPOSE.md`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/AUTOFA_DISCOVER_COMPOSE.md) / TraceBench [`AUTOFA_COMPOSE.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AUTOFA_COMPOSE.md).

## Hub manifest (compose stack parity)

Pinned hub cases in agent-evals-lab [`discover_ship_sketch_manifest.json`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/data/fixtures/discover_ship_sketch_manifest.json): **`skillevaluator-tier1-fail`** (`examples/skillevaluator/summary-sketch.json` → **hold**), **`autofa-kga-tier1-sketch`** (`examples/autofa/kga-skillevaluator-tier1-sketch.json` → **abstain_review**). Tier-1 paired compose: [`eval/compose_tier1_discover_stack.py`](../../eval/compose_tier1_discover_stack.py). Full portfolio gate: [`portfolio_goal_verify.sh`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/scripts/portfolio_goal_verify.sh).

## Adding a skill

1. Add `skills/<kebab-name>/SKILL.md` and append `<kebab-name>` to `eval/skillevaluator_catalog.TIER1_SKILL_IDS` (catalog parity test + local runner).
2. The local runner reads `TIER1_SKILL_IDS` directly. No separate workflow matrix needs an update.
3. `skillevaluator validate skills/<name> --tiers 1` locally until green.
