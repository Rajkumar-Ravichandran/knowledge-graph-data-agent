# Template parity vs the internal data agent

This public repo **mirrors the workflow** (KG gate → contract SQL → tiers → RCA → judge →
plugin), not the internal business domain or infrastructure.

## Parity (present)

| Area | Public form |
|---|---|
| Tiers 1–4 | `AGENTS.md`, `tiering`, resolver regex + clarification rules |
| KG resolver artifact | `spa kg resolve`, eval-agent resolver suite |
| Query contract + mutating guard | `spa sql`, hooks |
| Rate/mix RCA + judge L1/L2 | `spa rca`, `spa judge` |
| Tier 4 Modeling Brief (code gate) | `ModelingBrief` in `spa.analytics.causal` |
| Causal DAG + workflow | `causal-dag`, `causal-analysis-workflow`, `causal-method-selector` |
| Estimators | DiD, event study, staggered DiD, PSM, IV, DML, sensitivity (RV, E-value) |
| Skills / orchestration | 24 skills, analyst + specialist subagents |
| VOC (Mode A/C style) | `skills/voc`, transcript store |
| Plugin bundle + parity validation | `scripts/build_plugin.py`, `check_plugin_parity.py` |

## Intentionally dropped or thinner

| Internal piece | Public template |
|---|---|
| Warehouse SQL client | DuckDB demo, optional read-only PostgreSQL and bounded BigQuery adapters, and Databricks/Snowflake stubs |
| Company-specific segments, exec deck automation | Acme domain; `business-review` skill |
| Manager Hub / IES CS routing | `agent-hub`, `account-health` (fictional) |
| Tier 5 VOC ML semantic search (Mode B) | Needs full repo + models; plugin documents gap |
| **DoWhy** 4-step refutation library | Not bundled; use built-in sensitivity helpers |
| **Granger / VAR** automation | Not shipped as warehouse macros; document in workflow |
| Living DAG at enterprise scale (100+ edges) | Acme **starter** DAG + evidence log pattern |
| Neo4j default | Optional MCP backend; markdown is default |
| LLM judge eval harness | Programmatic eval only (`eval/run_eval.py`) |
| Company IAM / slack real webhooks | Placeholders + approval token pattern |

## Extending toward production parity

1. Grow `causal-dag` edges as you run Tier 4 analyses (evidence log append only).
2. Add `stats` time-series helpers if you need Granger/VAR on your warehouse.
3. Wire DoWhy behind `stats` optional extra if refutation graphs are required.
4. Add Tier 4 **answers** eval (JSONL) if you want LLM end-to-end scoring.
