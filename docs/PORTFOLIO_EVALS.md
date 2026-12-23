# Portfolio eval stack (knowledge-graph-data-agent)

This repo is the **warehouse analytics agent** slice: KG-grounded SQL, metric definitions, guarded tool output, and SkillEvaluator gates on every packaged skill.

| Repo | Complementary role |
|------|---------------------|
| [TraceBench](https://github.com/Rajkumar-Ravichandran/TraceBench) | Hub [`integrations/PORTFOLIO_EVALS.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/PORTFOLIO_EVALS.md); export via [`examples/tracebench/COMPOSE.md`](../examples/tracebench/COMPOSE.md). |
| [ds-decision-agents](https://github.com/Rajkumar-Ravichandran/ds-decision-agents) | Ship/hold simulators and causal designs when agent answers drive decisions. |
| [gemma-chart-reliability-benchmark](https://github.com/Rajkumar-Ravichandran/gemma-chart-reliability-benchmark) | Multimodal chart QA gold separate from SQL tool-output gates. |

## Local gates

```bash
make setup
make test                    # pytest CI mirror (.github/workflows/python-test.yml)
skillevaluator validate skills/sql --tiers 1
```

## TraceBench export (tool-output regression)

```bash
.venv/bin/python eval/export_tracebench_context.py \
  --benchmark-id kga-sql-context-v1 \
  --case-id fcr-vendor-sample \
  --input /tmp/query_result.txt \
  --evidence fcr_rate --evidence "channel: chat" --evidence PartnerB \
  --need-graph examples/tracebench/fcr-need-graph.json \
  --out /tmp/kga-context.json
```

Discover portable summaries: [`integrations/TRACE_BENCH_DISCOVER.md`](integrations/TRACE_BENCH_DISCOVER.md); hub compose catalog (**44** trend + **4** portfolio) [`DISCOVER_COMPOSE_CATALOG.md`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/DISCOVER_COMPOSE_CATALOG.md); **Manifest cases:** `skillevaluator-tier1-fail`, `autofa-kga-tier1-sketch` — [`DISCOVER_SHIP_MANIFEST_INDEX.md`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/DISCOVER_SHIP_MANIFEST_INDEX.md); gate [`portfolio_goal_verify.sh`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/scripts/portfolio_goal_verify.sh); agent context graph [`integrations/ACG_DISCOVER_CI.md`](integrations/ACG_DISCOVER_CI.md); sketch index (**52** offline `*-discover-import` rows — same count as TraceBench `EXPECTED_DISCOVER_IMPORTERS`) [`examples/portable-discover/README.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/examples/portable-discover/README.md). Row builders: [`integrations/SKILL_EVALUATOR_CI.md`](integrations/SKILL_EVALUATOR_CI.md), [`integrations/DAB_DISCOVER_CI.md`](integrations/DAB_DISCOVER_CI.md), [`integrations/BROWSECOMP_DISCOVER_CI.md`](integrations/BROWSECOMP_DISCOVER_CI.md), [`integrations/MCPMARK_DISCOVER_CI.md`](integrations/MCPMARK_DISCOVER_CI.md). Portfolio false-success discover: TraceBench [`ABSTAIN_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/ABSTAIN_DISCOVER.md) (ds-decision + gemma builders); code-review trend [`VERDICT`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/VERDICT.md) + CCT builder; agent-eval contract [`AEC_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AEC_DISCOVER.md) (hub [`AEC_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/AEC_DISCOVER_COMPOSE.md)); tool-serving rollup [`TEB_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/TEB_DISCOVER.md) (hub [`TEB_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/TEB_DISCOVER_COMPOSE.md)); Microsoft Waza skill eval [`WAZA_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/WAZA_DISCOVER.md) (hub [`WAZA_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/WAZA_DISCOVER_COMPOSE.md)); Microsoft ASSERT dimension rollup [`ASSERT_EVAL_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/ASSERT_EVAL_DISCOVER.md) (hub [`ASSERT_EVAL_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/ASSERT_EVAL_DISCOVER_COMPOSE.md)); Waku release gate [`WAKU_GATE_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/WAKU_GATE_DISCOVER.md), [`HINDSIGHT_SESSION_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/HINDSIGHT_SESSION_DISCOVER.md), [`SAFELABS_EVAL_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SAFELABS_EVAL_DISCOVER.md), [`CLAWPROBENCH_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/CLAWPROBENCH_DISCOVER.md), [`AGENTDOJO_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AGENTDOJO_DISCOVER.md), [`PINCHBENCH_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/PINCHBENCH_DISCOVER.md), [`SECLAW_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SECLAW_DISCOVER.md), [`ADR_DETECTOR_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/ADR_DETECTOR_DISCOVER.md), [`ADR_BENCH_RUN_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/ADR_BENCH_RUN_DISCOVER.md), [`KEVLAR_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/KEVLAR_DISCOVER.md), [`AGENT_EVAL_LOOP_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AGENT_EVAL_LOOP_DISCOVER.md) (hub [`WAKU_GATE_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/WAKU_GATE_DISCOVER_COMPOSE.md)). See [`integrations/TRACE_BENCH_CONTEXT.md`](integrations/TRACE_BENCH_CONTEXT.md), trending [`integrations/SKILLSBENCH.md`](integrations/SKILLSBENCH.md) (offline tier-1); portable eval rollup TraceBench [`SKILLSBENCH_DISCOVER`, [`NEMOGYM_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/NEMOGYM_DISCOVER.md) (`nemogym-discover-import`); [`SKILLSBENCH_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILLSBENCH_DISCOVER.md) (`skillsbench-discover-import`, hub [`SKILLSBENCH_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/SKILLSBENCH_DISCOVER_COMPOSE.md)); NeMo Gym eval rollup [`NEMOGYM_DISCOVER`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/NEMOGYM_DISCOVER.md) (`nemogym-discover-import`, hub [`NEMOGYM_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/agent-evals-lab/blob/main/integrations/NEMOGYM_DISCOVER_COMPOSE.md)).

## SkillEvaluator tier-1 (25 packaged skills)

Every folder under `skills/` is in `eval/skillevaluator_catalog.TIER1_SKILL_IDS` (catalog parity test + CI matrix). On `main`, passing rows roll into [`compose_tier1_discover_stack.py`](../eval/compose_tier1_discover_stack.py) → TraceBench discover imports → **`discover-ship-gate`** (sketch failure path: SkillEvaluator **hold**, AutoFA **abstain_review**). Workflow: [`.github/workflows/skillevaluator-tier1.yml`](../.github/workflows/skillevaluator-tier1.yml); local: `make discover-stack-sketch`.

## Trend intake

Rising agent-eval OSS is triaged in the improvement workspace `github-portfolio/TREND_LEDGER.jsonl`. Land measured twists (compression + evidence recall, tier-1 skills, need graphs) — not token-savings marketing.