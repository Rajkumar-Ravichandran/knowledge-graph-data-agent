# SkillsBench trend (offline gates only)

[benchflow-ai/skillsbench](https://github.com/benchflow-ai/skillsbench) (~2k★, Dec 2025) benchmarks **multi-skill agent workflows** via BenchFlow (`bench eval run`, Modal/Docker sandboxes, gym-style tasks).

## Portfolio twist: tier-1 SkillEvaluator before cloud benches

KGA does **not** run SkillsBench or Modal in CI. Ship skills that pass **NVIDIA SkillEvaluator tier-1** on every folder under `skills/`, then export TraceBench context benchmarks for tool-output retention ([`TRACE_BENCH_CONTEXT.md`](TRACE_BENCH_CONTEXT.md)).

| SkillsBench | This repo |
|-------------|-----------|
| BenchFlow task + oracle/agent runs | `skillevaluator validate skills/<name> --tiers 1` |
| 2+ skill composition tasks | Composable skills documented per package |
| Hugging Face trajectory datasets | Out of scope for pinned regression |

TraceBench maps skill static checks in [`SKILL_EVALUATOR.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILL_EVALUATOR.md). After local [`agent-skills-eval`](https://github.com/darkrishabh/agent-skills-eval) or Skillgrade summary runs, use [`AGENT_SKILLS_EVAL.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/AGENT_SKILLS_EVAL.md) / [`SKILLGRADE.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/SKILLGRADE.md) discover imports. Warehouse compose: [`TRACE_BENCH_DISCOVER.md`](TRACE_BENCH_DISCOVER.md). External SkillsBench scores are exploratory only.

Ledger: `github-portfolio/TREND_LEDGER.jsonl`.