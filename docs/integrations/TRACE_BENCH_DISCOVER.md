# TraceBench discover compose (warehouse agents)

KGA pins **tool-output retention** via `export_tracebench_context.py` and SkillEvaluator tier-1. TraceBench adds **offline discover imports** when external harness runs fail tasks (no live τ-bench / Harbor / sandboxes in KGA CI). Terminal-Bench / Harbor import path picker: TraceBench [`TERMINAL_BENCH_COMPOSE.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/TERMINAL_BENCH_COMPOSE.md).

## Compose order

1. **Tier-1 skills** — `skillevaluator validate skills/<name> --tiers 1` (see [`SKILL_EVALUATOR_CI.md`](SKILL_EVALUATOR_CI.md)).
2. **Context regression** — export JSON → TraceBench `context-benchmark` ([`TRACE_BENCH_CONTEXT.md`](TRACE_BENCH_CONTEXT.md)).
3. **Portable harness summaries** (author-maintained JSON from external runs):
   - MCPMark Verified task rollups → [`MCPMARK.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/MCPMARK.md) / `mcpmark-discover-import` (rows: [`eval/build_mcpmark_discover_summary.py`](../../eval/build_mcpmark_discover_summary.py), [`MCPMARK_DISCOVER_CI.md`](MCPMARK_DISCOVER_CI.md))
   - τ-bench tool–user sims → [`TAU2_BENCH.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/TAU2_BENCH.md) / `tau2-discover-import`
   - Harbor / Terminal-Bench → [`HARBOR_RUN_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/HARBOR_RUN_DISCOVER.md) / `harbor-run-discover-import`
   - RSI Eval trial exports → [`RSI_EVAL.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/RSI_EVAL.md) / `rsi-eval-discover-import`
   - DataAgentBench validate.py rollup → [`DAB_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/DAB_DISCOVER.md) / `dab-discover-import` (build rows via [`eval/build_dab_discover_summary.py`](../../eval/build_dab_discover_summary.py) + [`examples/dab/query-results-sketch.json`](../../examples/dab/query-results-sketch.json))
   - BrowseComp-Plus deep-research aggregate → [`BROWSECOMP_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/BROWSECOMP_DISCOVER.md) / `browsecomp-discover-import` (rows: [`eval/build_browsecomp_discover_summary.py`](../../eval/build_browsecomp_discover_summary.py) + [`examples/browsecomp/query-results-sketch.json`](../../examples/browsecomp/query-results-sketch.json); keep `retriever_label` stable)
   - Skill harness pass rates → [`SKILLGRADE.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILLGRADE.md) / `skillgrade-discover-import`
   - SkillEvaluator tier-1 failures → [`SKILLEVALUATOR_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILLEVALUATOR_DISCOVER.md) / `skillevaluator-discover-import` (rows: [`eval/build_skillevaluator_discover_summary.py`](../../eval/build_skillevaluator_discover_summary.py))
   - Same tier-1 failures as **AutoFA-style cards** (NVIDIA discover shape, no AutoFA CLI) → [`AUTOFA.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AUTOFA.md) / `autofa-discover-import` via [`eval/build_autofa_discover_export.py`](../../eval/build_autofa_discover_export.py) + `make autofa-compose`
   - claw-eval Pass^3 misses → [`CLAW_EVAL.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/CLAW_EVAL.md) / `claw-eval-discover-import`
   - FrontierHarness CLI configs → [`FRONTIER_HARNESS.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/FRONTIER_HARNESS.md) / `frontier-harness-discover-import`
   - SanityHarness weighted coding tasks → [`SANITYHARNESS.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SANITYHARNESS.md) / `sanityharness-discover-import`
   - ResolveLab fault-proxy casedesk grades → [`RESOLVELAB_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/RESOLVELAB_DISCOVER.md) / `resolvelab-discover-import`
   - Tracely CI regression gate manifests → [`TRACELY_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/TRACELY_DISCOVER.md) / `tracely-discover-import`
4. **Decisions** — when answers drive ship/hold, stack [`ds-decision-agents` `TRACE_DISCOVER_COMPOSE`](https://github.com/Rajkumar-Ravichandran/ds-decision-agents/blob/main/docs/integrations/TRACE_DISCOVER_COMPOSE.md) abstain gates.

Sketch index (**26** offline importers; includes `acg-discover-import`): TraceBench [`examples/portable-discover/README.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/examples/portable-discover/README.md). Hub manifest: agent-evals-lab `verify_discover_ship_sketches.py` (**28** cases). RELAI stack: TraceBench [`PORTFOLIO_RELAI_STACK.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/PORTFOLIO_RELAI_STACK.md).