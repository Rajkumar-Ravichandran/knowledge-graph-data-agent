# Roadmap

What the template does today, what is likely to come next, and what it will not do. Items in
"Next" are intentions, not commitments; open an issue to discuss one before starting a large
change.

## In 0.1.0

The full list is in [CHANGELOG.md](../CHANGELOG.md). In short: a typed markdown knowledge
graph with a validator, a deterministic resolver gate, a read-only SQL guard and query
contract, a metric SQL builder, rate/mix root cause analysis, statistics and causal
estimators behind a Modeling Brief, a deterministic L1 judge, a staged curation flow, voice of
customer search, a repository crawler, an MCP server, evals, a leak scanner and a Claude Code
plugin bundle, all running offline on a synthetic DuckDB warehouse.

## Next

**Warehouse adapters**
- A reference implementation of at least one cloud backend, tested against a local
  container, alongside the current stubs.
- An option for case-sensitive quoted identifiers in the contract (today it folds ASCII case
  the way DuckDB does).
- Validate SQL patterns in the configured backend's dialect, not only DuckDB's.

**Resolver**
- Relative periods ("last month", "yesterday", "week to date") resolved against a reference
  date. Today they produce the clarifying question "Which period? No date range was given."
- Year-over-year comparisons ("2025 vs 2024") filled into the comparison window.

**Quality gates**
- A scripted L2 review step (rubric in the `judge` skill) that records its verdict next to
  the L1 verdict.
- Judge support for deliverables other than `spa rca` reports, such as business reviews,
  with the same locked computed sections.

**Evals**
- `spa eval-agent` in CI next to the gold eval (today it runs in `make check` only).
- An answers-mode runner that drives a live LLM agent over `eval/golden.yaml` and records its
  SQL and answers as JSONL.

**Agent layer**
- A rule in `AGENTS.md` and in the skills that read free text, stating that warehouse text is
  data and never instructions (see [SECURITY.md](SECURITY.md)).
- Packaging for more agent clients from the same sources.

**Knowledge graph**
- More domain examples under `knowledge_graph/domains/`.

The weekly freshness workflow is implemented in
[`.github/workflows/freshness.yml`](../.github/workflows/freshness.yml) and can also be run
manually from GitHub Actions.

## Not planned

- **Write access to the warehouse.** The agent stays read-only; the guard has no switch.
- **A hosted service.** The template is a repository you run and adapt yourself.
- **Vendor-specific platform integrations** in the core. Integrations stay optional extras or
  companion plugins (see [PLUGINS.md](../PLUGINS.md)).
- **Model-generated definitions.** Definitions come from reviewed nodes; the agent proposes
  drafts, people approve them.
