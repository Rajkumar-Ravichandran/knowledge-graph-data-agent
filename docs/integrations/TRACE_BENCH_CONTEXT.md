# TraceBench context integration

[KGA](https://github.com/Rajkumar-Ravichandran/knowledge-graph-data-agent) agents can emit **large SQL or tool payloads**. Trending repos compress that text before it hits the model; our twist keeps **metric- or KG-defined evidence** and measures retention, not token marketing.

## Local helper

```python
from spa.util.tool_output_compress import compress_tool_output, evidence_recall

required = ["fcr_rate", "mandatory_filter: exclude_qa"]
compressed = compress_tool_output(raw_tool_text, required)
assert evidence_recall(compressed, required) == 1.0
```

Implementation mirrors the TraceBench `log-dedupe` strategy ([TraceBench PR #79](https://github.com/Rajkumar-Ravichandran/TraceBench/pull/79), `integrations/HEADROOM.md`).

Evidence markers are literal, non-empty substrings. Do not repeat a marker in the required list. The helper rejects empty or duplicate markers and invalid line limits. A marker that is absent from the raw output causes export to fail; this is a retention check, not proof that the value is correct. Need graphs reject unknown parents, duplicate edges, self-edges, and cycles before export. When you set `max_calls`, the compressor keeps evidence calls first and can drop other context.

## Regression eval (offline)

```bash
make setup
.venv/bin/python -m pytest tests/test_tool_output_compress.py -q
```

Export a one-case benchmark (after saving raw SQL/tool text to a file):

```bash
.venv/bin/python eval/export_tracebench_context.py \
  --benchmark-id kga-sql-context-v1 \
  --case-id fcr-vendor-sample \
  --input /tmp/query_result.txt \
  --evidence fcr_rate \
  --evidence "channel: chat" \
  --evidence PartnerB \
  --need-graph examples/tracebench/fcr-need-graph.json \
  --out /tmp/kga-context.json
```

Then on a machine with [TraceBench](https://github.com/Rajkumar-Ravichandran/TraceBench) installed:

```bash
tracebench context-benchmark /tmp/kga-context.json --json-out /tmp/report.json
tracebench context-relai-export /tmp/kga-context.json --json-out /tmp/relai-audit.json
```

The RELAI bundle feeds [agent-eval-loop](https://github.com/relai-ai/agent-eval-loop) discover workflows; context gates stay deterministic. See TraceBench [`AGENT_EVAL_LOOP.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AGENT_EVAL_LOOP.md) and [`PORTFOLIO_RELAI_STACK.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/PORTFOLIO_RELAI_STACK.md)

## Need-graph coverage (ProactiveInquirer twist)

For multi-hop tool traces, pass `--need-graph` (see `examples/tracebench/fcr-need-graph.json`) so child evidence only counts after parent markers appear (judge-free horizontal/vertical proactivity). See TraceBench [`PROACTIVE_INQUIRER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/PROACTIVE_INQUIRER.md).

Bundled export smoke: [`examples/tracebench/COMPOSE.md`](../../examples/tracebench/COMPOSE.md) and `fcr-query-result.txt`.

## Evidence abstain stack (warehouse + GUI)

| Failure mode | KGA | TraceBench gate |
|--------------|-----|-----------------|
| Compression drops metric phrases | `compress_tool_output` + export | `required_evidence` on `context-benchmark` |
| Child metric cited before vendor context | `--need-graph` export | `minimum_need_graph_recall` |
| Agent claims success without GUI state | N/A (pixels/tools elsewhere) | [`EVIDENCE_LEDGERS.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/EVIDENCE_LEDGERS.md) `evidence-ledger-score` |

Warehouse agents should pass KGA export gates before you trust GUI-side abstain scores on a mixed trace.

## Multi-agent cost caps (AgentBus)

When a local gateway records **per-model USD** on each call (e.g. [StaysUp/agentbus](https://github.com/StaysUp/agentbus)), export OTLP with `agentbus.cost.usd` on billed spans. Pin regression in TraceBench with `max_total_cost_usd`—no live gateway, no LLM judge. See TraceBench [`integrations/AGENTBUS.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AGENTBUS.md) and fixture `examples/agentbus-delegation.otlp.json`.

Context compression gates and cost gates are **orthogonal**: keep `required_evidence` for retention; add cost assertions only when your runtime documents USD on spans.

## SkillEvaluator

NVIDIA [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) targets skill **folders**; KGA skills should pass tier-1 static checks before release. Trajectory and tool-output gates stay in TraceBench. See TraceBench `integrations/SKILL_EVALUATOR.md` and [`SKILL_EVALUATOR_CI.md`](SKILL_EVALUATOR_CI.md) for the `skills/sql` pilot workflow.
