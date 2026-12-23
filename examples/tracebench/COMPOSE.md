# TraceBench compose (KGA exports)

Bundled fixtures for offline regression without `/tmp` placeholders.

## Export context benchmark

```bash
.venv/bin/python eval/export_tracebench_context.py \
  --benchmark-id kga-sql-context-v1 \
  --case-id fcr-vendor-sample \
  --input examples/tracebench/fcr-query-result.txt \
  --evidence fcr_rate \
  --evidence "channel: chat" \
  --evidence PartnerB \
  --need-graph examples/tracebench/fcr-need-graph.json \
  --out /tmp/kga-context.json
```

## Run on TraceBench (separate install)

```bash
tracebench context-benchmark /tmp/kga-context.json
tracebench context-relai-export /tmp/kga-context.json --json-out /tmp/relai.json
```

## Sibling gates (same portfolio story)

| Layer | TraceBench doc | When |
|-------|----------------|------|
| Flat evidence recall | `context-benchmark` | SQL/tool text compression |
| Need-graph order | `PROACTIVE_INQUIRER.md` | Multi-hop proactive evidence |
| GUI abstain | `EVIDENCE_LEDGERS.md` | Compressed GUI trajectories |
| Memory bank | `HINDSIGHT.md` | Wrong-bank recall OTLP |
| Answer facts (tool platform) | `AGENT_EVAL_PLATFORM.md` | `general-case-context-import` on GeneralCase JSONL |

## Tier-1 discover stack (SkillEvaluator + AutoFA + ship gate)

```bash
python eval/compose_tier1_discover_stack.py \
  --rows examples/skillevaluator/discover-rows-sketch.json \
  --run-id kga-tier1-sketch \
  --out-dir output/discover-stack \
  --tracebench-import
```

Sketch with one tier-1 failure → SkillEvaluator discover **hold**, AutoFA cards → **`discover-ship-gate` abstain_review**. Wired in `make discover-stack-sketch` / `make check`.

Hub: [TraceBench `integrations/PORTFOLIO_EVALS.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/PORTFOLIO_EVALS.md).