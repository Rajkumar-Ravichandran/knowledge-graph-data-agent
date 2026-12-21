# Portfolio eval stack (knowledge-graph-data-agent)

This repo is the **warehouse analytics agent** slice: KG-grounded SQL, metric definitions, guarded tool output, and SkillEvaluator gates on every packaged skill.

| Repo | Complementary role |
|------|---------------------|
| [TraceBench](https://github.com/Rajkumar-Ravichandran/TraceBench) | Deterministic `context-benchmark` on exported tool text; RELAI / AutoFA / agent-crop discover imports; harness stats via Harbor/Roller paired bridges. |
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

See [`integrations/TRACE_BENCH_CONTEXT.md`](integrations/TRACE_BENCH_CONTEXT.md) and [`integrations/SKILL_EVALUATOR_CI.md`](integrations/SKILL_EVALUATOR_CI.md).

## Trend intake

Rising agent-eval OSS is triaged in the improvement workspace `github-portfolio/TREND_LEDGER.jsonl`. Land measured twists (compression + evidence recall, tier-1 skills, need graphs) — not token-savings marketing.