# Service performance data agent (template)

**Agents unpacking the zip:** start with **[AGENT_QUICKSTART.md](AGENT_QUICKSTART.md)** (setup,
mandatory resolver → query → judge flow, and example mock business questions). Humans can
stay on this page or use [docs/ONBOARDING.md](docs/ONBOARDING.md).

A template for building a **data agent that answers business questions from a warehouse
without making numbers up**. A markdown knowledge graph defines what every metric, table and
segment means. Deterministic code enforces those definitions on every query. An LLM agent
(Claude Code, Cursor, an MCP client, or anything that can run shell commands) plans and
explains on top.

It ships with a fictional support-operations company, **Acme Support**, and a synthetic
warehouse with four planted anomalies. Everything runs offline, with no credentials.

## Why

Language models are good at turning a vague question into a plan and at explaining a
result. They are bad at remembering that a table contains QA traffic, that a literal is
lowercase, or that a blended rate moved because the mix changed. Analysts are good at those
things, but that knowledge usually lives in people's heads and old chat threads.

This template puts that knowledge in reviewable markdown files and makes code enforce it:

- A query that forgets a documented mandatory filter is rejected before it runs.
- A wrong-case literal (`'Chat'` for `'chat'`) gets a "did you mean" warning instead of a
  silent zero.
- A report whose numbers, directions or drivers do not match the analysis fails a
  deterministic quality gate.
- New knowledge the agent learns is staged for a person to approve, never written straight
  into the graph.

## Quickstart

Requires Python 3.13–3.15 and `make`. The default setup uses Python 3.15. Use an **editable** install (`make setup` or
`pip install -e '.[dev]'`); a plain `pip install .` does not bundle `knowledge_graph/`.

```bash
python3.15 --version             # Confirm the current default interpreter.
make setup                       # Use Python 3.15; override with PYTHON=python3.13 or python3.14.
make setup PYTHON=python3        # Use this alias only when it resolves to Python 3.13–3.15.
.venv/bin/spa data generate      # synthetic warehouse in $SPA_HOME/demo (default ~/.spa, outside the repo)
make check                       # lint, tests, KG validation, leak scan, both evals
```

On a laptop this takes about a minute. Then ask it something:

```bash
.venv/bin/spa kg resolve "Why did first-contact resolution drop between 2025-08-04 and 2025-08-17?"
.venv/bin/spa kg resolve "What was FCR week to date?"
.venv/bin/spa kg resolve "How did FCR in 2025 compare with 2024?"
.venv/bin/spa metric fcr_rate --start 2025-08-04 --end 2025-08-17 --by vendor
.venv/bin/spa rca fcr_rate --baseline 2025-07-21:2025-08-03 --current 2025-08-04:2025-08-17 \
    --out ~/.spa/output/fcr.md
.venv/bin/spa judge ~/.spa/output/fcr.md
```

The last two commands find that `vendor x channel = partner_b | chat` explains 85% of the
drop, and the judge returns `L1 verdict: PASS`. New to the project? Start with
[docs/ONBOARDING.md](docs/ONBOARDING.md).

The resolver accepts relative periods against the current UTC date: `yesterday`, `last week`, `last month`,
`last quarter` or `previous quarter` (the previous Sunday-based reporting week, calendar month or
calendar quarter), rolling windows such as `last 7 days`, `past 30 days`, or `last 2 weeks` (1–366
inclusive days ending today; `N weeks` means `7 × N` days; standalone `previous N days/weeks` ends
yesterday, and in a comparison it immediately precedes the other window), plus week, month, quarter,
or year to date. Rolling windows can be compared, for example `last 7 days vs previous 7 days` or
`last 2 weeks vs previous 2 weeks`. Counted completed calendar months are available as
`previous 3 months` (1–12 months ending with the last complete month); when compared with a
dated period, that window is aligned to immediately precede it. Rolling calendar-month windows
are also available as `last`, `past`, `trailing`, or `rolling N months` (1–12 months, inclusive
of today; the start is the day after the same calendar date N months earlier, clamped at month
ends). When compared with `previous N months`, the comparison window immediately precedes the
rolling window without overlap. It writes the resolved ISO date window into the artifact so
downstream analysis uses explicit dates.
Year-over-year questions such as `FCR 2025 vs 2024` also resolve to separate full-year windows.

## What happens when it answers a question

1. **Resolve** (`spa kg resolve`). The question is mapped to knowledge graph nodes: metric
   `fcr_rate`, the window, tier 3 (root cause), the table and its mandatory `is_test`
   filter, and any data incidents or prior findings that touch the window. A question the
   graph cannot answer gets a clarifying question, not a guess.
2. **Query** only through the read-only, contract-checked executor (`spa sql`,
   `spa metric`). A syntax-tree guard allows exactly one `SELECT`; the query contract checks
   tables, mandatory filters, columns and literals against the graph.
3. **Decompose** the change (`spa rca`): a significance test, data checks, a rate/mix
   decomposition by every reachable dimension, then a joint drill-down.
4. **Gate** the write-up (`spa judge`): required sections, machine-readable `SIGNAL` lines,
   values inside each metric's valid range and, given the evidence file `spa rca --out`
   writes, every number, direction and driver checked against what the queries returned.
5. **Propose** what it learned as a staged draft that a person reviews (`spa kg review`).

The optional local Ollama answer evaluator requires exact row and column references for numeric
values taken from executed SQL results. It replaces each reference with the value from that field.
An unsupported numeric value gets a fixed response and a failing evaluation check. Numbers copied
unchanged from the question are allowed. This check does not verify the meaning of free-form prose
or numbers written as words.

### Optional analyst coaching

Users can ask the agent to teach an analytics topic, practice a workflow, or quiz them. The
`analyst-coach` skill uses one question at a time, short checks, and exercises on the synthetic
Acme warehouse. It keeps progress in the active conversation. Normal resolver, SQL, evidence,
and causal-analysis gates remain in force.

```mermaid
flowchart LR
    Q[Question] --> R[KG resolver<br/>spa kg resolve]
    KG[(knowledge_graph/<br/>markdown nodes)] --> R
    R --> B[SQL builder<br/>or agent SQL]
    B --> G[Read-only guard<br/>sqlglot AST]
    G --> C[Query contract<br/>mandatory filters, literals, columns]
    KG --> C
    C --> X[Cache / backend<br/>DuckDB, PostgreSQL, BigQuery, Snowflake; Databricks stub]
    X --> A[Analysis<br/>RCA, stats]
    A --> J[L1 judge<br/>structure, ranges, grounding]
    J --> O[Deliverable]
    A -. staged draft .-> S[_staged/ -> human review]
    S --> KG
```

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains the design and the reasons behind it.

## Feature tour

| Feature | Where it lives | Try it |
|---|---|---|
| Knowledge graph: 125 typed markdown nodes (metrics, tables, segments, dimensions, SQL patterns, lexicon, incidents, findings, methodology, domains) | `knowledge_graph/` | `spa kg show fcr_rate` |
| Schema and validator | `knowledge_graph/SCHEMA.md`, `src/spa/kg/` | `spa kg validate --strict` |
| Resolver gate with tiers 1 to 4 | `src/spa/kg/resolve.py` | `spa kg resolve "<question>"` |
| Read-only SQL guard, query contract, cache, backends | `src/spa/sql/` | `spa sql "<sql>"` |
| Metric SQL built from node definitions | `src/spa/sql/builder.py` | `spa metric <id> --show-sql` |
| Root cause analysis (rate/mix) | `src/spa/rca.py`, `src/spa/analytics/rate_mix.py` | `spa rca <metric> --baseline A:B --current C:D` |
| Statistics and causal estimators (tier 4, behind a Modeling Brief) | `src/spa/analytics/` | skills `stats`, `causal` |
| Business review against targets with intention-to-target bands | `src/spa/analytics/business_review.py`, `knowledge_graph/TARGETS.md` | skill `business-review` |
| L1 and L2 quality gates | `src/spa/judge.py`, `src/spa/judge_l2.py` | `spa judge <report> [--l2-review FILE]` |
| Staged curation flow | `src/spa/kg/review.py`, `knowledge_graph/_staged/` | `spa kg review` |
| Voice of customer: TF-IDF and hybrid local search, trending, friction points | `src/spa/voc/`, `scripts/voc_query.py` | `scripts/voc_setup.sh` |
| Local TinyASR audio import into an isolated, searchable VOC corpus | `src/spa/voc/audio.py`, `spa voc transcribe` | `docs/integrations/TINYASR.md` |
| Repository crawler that stages table and SQL-pattern drafts | `src/spa/crawler/`, `scripts/crawl_github.py` | `python scripts/crawl_github.py crawl <path>` |
| Read-only change-impact report from modified SQL to documented tables and metrics | `src/spa/kg/change_impact.py` | `spa kg change-impact --base origin/main` |
| Agent layer: routing core, 25 skills, 2 subagents, 5 commands, hooks | `AGENTS.md`, `skills/`, `agents/`, `commands/`, `hooks/` | open the repo in your agent |
| Pinned static skill-security audit with exact reviewed findings and incomplete-scan failure | `scripts/audit_agent_skills.py`, `security/` | [`make skill-security`](docs/integrations/SKILL_SECURITY.md) |
| Codex project skills generated from the shared skill sources | `.agents/skills/`, `scripts/build_codex_skills.py` | automatically discovered when Codex opens the repo |
| Installable Codex plugin with shared skills and a local read-only knowledge-graph MCP server | `.agents/plugins/marketplace.json`, `plugins/knowledge-graph-data-agent/`, `scripts/build_codex_plugin.py` | add this repository's Codex marketplace, then install `knowledge-graph-data-agent` |
| MCP server over the graph (markdown default, optional Neo4j) | `mcp_server/` | `python -m mcp_server --list-tools` |
| Graph export and offline HTML view | `graph/` | Install with `pip install -e '.[graph]'`, then run `python graph/visualize.py --out ~/.spa/output/kg.html` |
| Evals: golden SQL, trap queries, resolver and RCA suites | `eval/`, `src/spa/evals/` | `spa eval`, `spa eval-agent` |
| Leak scanner for secrets, private names, and Unicode bidirectional controls | `scripts/scan_sensitive.py` | `spa scan` |
| Local MinerU Middle JSON structure and parse provenance check | `src/spa/evidence.py`, `docs/integrations/MINERU.md` | `spa evidence verify-mineru FILE [--require-full-document] [--json]` |
| Plugin bundle built from the sources | `scripts/build_plugin.py`, `plugin/` | `python scripts/build_plugin.py` |
| Environment check | `src/spa/doctor.py` | `spa doctor` |

### Measure the effect of a skill

The repository includes a paired, offline comparison of the SQL skill on 14 fixed prompts.
In one run with `qwen3.5:4b`, the pass rate was 21.4% without the skill and 42.9% with it
(3 wins, 0 losses, 11 ties). This is a small descriptive result. It does not establish an
effect for other models or workloads. Read the [run record](eval/results/skill-ablation-qwen3.5-4b-2026-12-17.md)
and the [evaluation method and repeat instructions](eval/README.md).

## Review SQL changes against metric lineage

`spa kg change-impact` compares the current working tree with a local Git base reference. It
reads changed SQL and Python files that contain SQL. For modified files, the report shows table
references from both versions and lists added or removed reads and writes. It keeps removed
references in the candidate metric impact, so a deleted dependency remains visible during review.
It maps static references to documented table and metric nodes and reads deleted SQL from the base
commit. The report is a review hint. It does not prove that a metric changed. Dynamic SQL and
indirect lineage can be missed.

```sh
git fetch origin main
spa kg change-impact --base origin/main
spa kg change-impact --base origin/main --json
```

Parser fallbacks are marked as incomplete. Unmapped table names appear in the report so a
reviewer can identify a gap in the knowledge graph. Sensitive paths and generated files are
excluded. JSON includes `prior_source_tables`, `prior_target_tables`, and added/removed table
fields for modified files.

For commit reviews, you can also expose the graph's metric contracts to
[Open Code Review](docs/integrations/OPEN_CODE_REVIEW.md) through a read-only MCP bundle. The graph
adds domain evidence; the code review tool still needs to verify the changed code and report
uncertainty when the graph does not define the rule.

## Hybrid transcript retrieval

Voice-of-customer search can combine sparse TF-IDF and dense embedding ranks with reciprocal
rank fusion. This follows a retrieval pattern also used by [Hindsight](https://github.com/hindsightai/hindsight),
adapted to the local transcript corpus and its topic/date filters. It does not compare raw scores
from different models, and its fused score is not a probability. Install the optional local model
and run:

```sh
scripts/voc_setup.sh --embeddings
.venv/bin/python scripts/voc_query.py --backend hybrid search "password reset link expired"
```

The embedding model downloads from the public model hub on first use. Inference runs locally and
does not require an API key. The default TF-IDF backend remains dependency-free.

## How agents use it

Every route ends at the same `spa` commands, so the guard, contract and judge apply no
matter which agent is driving.

- **Claude Code, from a clone.** Open the repository. `CLAUDE.md` points the agent at
  `AGENTS.md`, the routing core (tiers, skills, policies). Skills in `skills/` call `spa`
  commands; the `analyst` and `specialist` subagents live in `agents/`.
- **Codex.** Open the repository in Codex. Project skills are available from
  `.agents/skills/` and are generated from `skills/` with
  `python scripts/build_codex_skills.py`. The repository `AGENTS.md` remains the shared
  routing and safety policy. To use the skills outside this clone, add the Codex marketplace
  in `.agents/plugins/marketplace.json` and install the generated
  `plugins/knowledge-graph-data-agent/` bundle. It exposes skills, the local CLI runtime,
  and a read-only MCP server over the synthetic graph. It requires a local executor. First
  MCP startup installs the optional MCP SDK into the managed Python environment.
- **Gemini CLI.** Run Gemini CLI from the repository. `GEMINI.md` imports the shared
  `AGENTS.md` policy, and Gemini CLI discovers the project skills in `.agents/skills/`.
  Run `/skills list` to check the discovered skills. Gemini asks before it activates a skill.
- **Claude Code, as a plugin.** The repository root is a plugin marketplace
  (`.claude-plugin/marketplace.json`) that installs the bundle in `plugin/`. The bundle
  carries the skills, commands, hooks, the knowledge graph and the library, and creates its
  own virtual environment under `$SPA_HOME/venv` on first use. See [PLUGINS.md](PLUGINS.md).
- **Cursor.** `.cursor/rules/data-agent.mdc` is always applied and points at `AGENTS.md`;
  `warehouse.mdc` and `docs-workflow.mdc` apply to SQL and deliverable work.
- **Any MCP client.** `python -m mcp_server` serves the graph as tools (`kg_search`,
  `kg_get_metric_context`, `kg_stage_draft` and others). Copy the entry from
  `.mcp.json.example`; install the `mcp` extra first. See
  [mcp_server/README.md](mcp_server/README.md).
- **Anything else.** An agent that can run shell commands only needs `AGENTS.md` and the
  `spa` CLI. From Python, `spa.sql.executor.run_sql(sql)` returns a result whose `.df` is a
  pandas DataFrame.

Hooks add a second line of defence in Claude Code: `hooks/guard_mutating_sql.py` blocks
mutating SQL in shell commands, and `hooks/session_start.sh` creates a scratch directory and
injects the routing core.

## Build a new solution on it

The demo domain is an example, not a dependency. To point the template at your own data:

1. Fork it and create your private denylist at `~/.spa/denylist.txt`.
2. Implement a backend for your warehouse ([docs/SETUP_WAREHOUSE.md](docs/SETUP_WAREHOUSE.md)).
3. Document your tables (`spa kg draft-table`), then metrics, segments and dimensions
   ([docs/KG_AUTHORING.md](docs/KG_AUTHORING.md)). `spa new-domain <name>` gives a subject
   area its own folder.
4. Add golden questions to `eval/` and keep `make check` green.

[docs/EXTENDING.md](docs/EXTENDING.md) walks through each step.

## The `spa` command line

| Command | What it does |
|---|---|
| `spa data generate [--seed N] [--path FILE]` | Build the synthetic Acme warehouse (DuckDB) and its private ground truth |
| `spa kg validate [--strict] [--fail-stale] [--files ...]` | Validate nodes against `knowledge_graph/SCHEMA.md` (staleness fails only with `--fail-stale`) |
| `spa kg pack --out FILE` / `spa kg verify FILE` / `spa kg compare OLD NEW` | Build, verify, and review changes between deterministic local snapshots of approved graph nodes; staged drafts are excluded |
| `spa kg export-ossie --out FILE` | Export tables, metrics and supported joins as a local Apache Ossie YAML model |
| `spa kg resolve "<question>" [--json] [--out FILE]` | The mandatory gate: map a question to nodes, tier, window, caveats |
| `spa kg provenance [--details] [--fail-missing]` / `spa kg source-impact <source-id> [--json]` | Audit citation coverage / list live nodes that cite a source before it changes |
| `spa kg history <node-id> [--as-of YYYY-MM-DD] [--json]` | Inspect committed node versions and source IDs, or select the latest recorded version on a date |
| `spa evidence verify-langextract FILE [--require-all-grounded] [--json]` | Check LangExtract JSONL character intervals against the source text embedded in each local record |
| `spa evidence verify-mineru FILE [--require-full-document] [--json]` | Check MinerU Middle JSON page and block provenance, report parser settings, and optionally require a full-document parse |
| `spa kg change-impact --base REF [--json]` | Parse changed SQL and Python-with-SQL files and list documented metrics that may depend on their tables |
| `spa kg show <id>` / `spa kg index` | Print a node / regenerate `INDEX.md` |
| `spa kg review [--diff ID \| --impact ID \| --approve ID \| --reject ID --note TEXT \| reindex]` | Review staged changes, including declared dependency impact (default: list drafts) |
| `spa kg draft-table <table> [--domain NAME]` / `spa kg drift` | Stage a table node from the live schema / compare table nodes with the warehouse |
| `spa sql "<sql>"` (or `--sql`, `-f FILE`, `--stdin`) `[--format table\|json\|csv] [--spreadsheet-safe] [--max-output-bytes N] [--out FILE] [--no-cache] [--case-sensitive-quoted-identifiers]` | One read-only, contract-checked query, with bounded stdout output or a complete local result file |
| `spa metric <id> --start --end [--segment] [--by] [--filter d=v] [--grain] [--show-sql] [--max-output-bytes N]` | A metric computed from its KG definition |
| `spa rca <metric> --baseline A:B --current C:D [--dims] [--segment] [--filter] [--out FILE]` | Deterministic root cause analysis |
| `spa quality drift --reference FILE --current FILE --columns A,B [--json]` | Offline cohort drift checks with effect sizes and false-discovery-rate adjustment |
| `spa judge <report> [--evidence FILE] [--json] [--require-evidence] [--l2-review FILE]` | L1 gate with locked computed sections plus an optional validated reviewer-authored L2 scorecard |
| `spa eval [--mode gold\|answers ...]` | Golden SQL, trap and RCA prompts (`eval/run_eval.py`) |
| `spa eval-agent [--agent mod:fn] [--suites ...] [--fail-under X]` | Score a live agent function on the resolver, SQL and RCA suites |
| `spa scan [--summary] [--no-denylist]` | Secrets and private-name scan |
| `spa cache clear` | Delete cached query results and schemas |
| `spa new-domain <name>` | Scaffold `knowledge_graph/domains/<name>/` |
| `spa doctor [--json]` | Check the local setup and print a fix for each problem |

`spa kg history` reads committed Git versions for one current node path. It shows commit
metadata, the recorded `last_verified` value, source IDs, and a content digest. It does not
print old node text or change files. `--as-of` selects the latest recorded commit on or before
the requested date, using UTC day boundaries so the result does not depend on the machine's
timezone. The command follows Git-detected renames of a node file. It does not follow copies or
renames that Git cannot identify, and a commit date is not proof of when a business fact became
true.

### Portable knowledge graph snapshots

`spa kg pack` writes a deterministic `.spakg` file after strict graph validation. The archive contains typed Markdown nodes and the approved root reference files. It excludes templates, rejected files, and staged drafts. Repeated packs of unchanged content produce the same archive bytes. Existing output files are not overwritten.

```bash
spa kg pack --out ./acme-support.spakg
spa kg verify ./acme-support.spakg
spa kg compare ./acme-support-previous.spakg ./acme-support.spakg
mkdir -p ./imported
unzip ./acme-support.spakg -d ./imported
SPA_KG_ROOT=./imported/knowledge_graph spa kg validate --strict
```

Verification checks archive paths, size limits, per-file SHA-256 values, the content-root digest, and the graph schema. The printed digest can pin a snapshot in a review or deployment record. SHA-256 detects content changes. It does not prove who created the archive. Verify a trusted digest through a separate channel when publisher identity matters. This local snapshot does not provide encryption, a signature, or a vector-search service.

`spa kg compare OLD NEW` verifies both snapshots before it reports added, removed, and modified files. Its JSON output includes file paths, sizes, hashes, node counts, and both content-root digests. It does not print node contents or claim that a change is correct. Review the source nodes before you use the new snapshot.

### Apache Ossie export

`spa kg export-ossie --out ./service.ossie.yaml` converts the approved tables, metrics and
supported equality joins, including composite keys, to the Apache Ossie YAML model. The target
file must not already exist. Grain metadata in the form `one row per key_a and key_b` or
`one row per key_a, key_b` exports as a composite primary key.
The exporter uses no model, API key, network connection or inference step. It records KGA filters,
join rules and metric checks in a KGA vendor extension. Declared alternate unique keys export as
Ossie `unique_keys` and help determine relationship cardinality. A consumer that ignores this extension
does not enforce those KGA safeguards. The export targets Ossie core spec `0.3.0.dev0`, which is a
draft and can change. The exporter reports joins that it cannot represent as portable
relationships; it keeps their original definitions in the KGA extension. Review the output before
you give it to another tool.

`spa kg import-ossie ./service.ossie.yaml` stages supported datasets and metrics for normal
human review. Import accepts simple field-to-column mappings, alternate unique keys, and metrics
that include KGA formula extensions. It rejects computed fields, model-level metrics, duplicate YAML keys, name
conflicts, and extensions that KGA cannot preserve before it writes drafts. Warnings identify
other field metadata that KGA does not preserve. If a staging write fails, it removes drafts
written by that import batch. It lists
relationships as warnings because staged tables are
not yet visible to each other's validation. After all referenced table drafts are approved, stage
their relationships as table-update drafts:

```sh
spa kg import-ossie-relationships ./service.ossie.yaml
```

This second pass accepts equality joins between simple fields on approved KGA tables whose source
names match the OSSIE datasets. It rejects missing tables, fields, aliases, duplicate keys, and
computed fields before it writes drafts. KGA stores joins as conditions, not OSSIE relationship
names or cardinality; export infers cardinality from the declared table grain and alternate unique
keys. Review each staged
update and its join condition before approval. Neither command approves definitions automatically.
Ossie `0.3.0.dev0` remains a draft standard, so review the source and every generated draft.

Run `spa <command> --help` for every flag.

`spa quality drift` reads two local CSV cohorts and compares only the explicitly selected
columns. It reports numeric distribution changes, categorical changes when cell counts support a
chi-square test, and missing-rate changes separately. Benjamini–Hochberg adjusts valid p-values;
small samples and sparse categories are reported as warnings. Install the `[stats]` extra to use
the numeric and categorical distribution tests. The default practical-effect threshold is a
generic screening value; calibrate it on historical data before using a failing report as an
automated production gate.

For explicit numeric bounds and robust outlier screening in Python, use
`spa.analytics.data_quality.numeric_profile(frame, "amount", minimum=0, maximum=100)`.
Bounds fail when values are outside the inclusive range. Missing, non-numeric and infinite
values fail. Outlier screening uses median absolute deviation, with an interquartile-range
fallback when MAD is zero. If both scales are zero for a non-constant column, the check warns
that outlier detection is not evaluable instead of reporting a pass. Detected outliers warn and
include sample rows. Add checks to
`run_checks(..., numeric_bounds={"amount": (0, 100)})` when you want them in a composite report.
Outlier screening is a review signal, not a claim that a value is wrong.
For a knowledge-graph table, pass `numeric_bounds={"amount": (0, 100)}` to
`run_table_checks(...)`; the table read keeps its mandatory knowledge-graph filters.
Run the same check on a local CSV with `spa quality profile --csv metrics.csv --column amount
--minimum 0 --maximum 100 --json`. The command returns exit code 1 for invalid values or bound
violations, and exit code 0 for pass or warning. Add `--no-outliers` to disable outlier warnings.

## Project layout

| Path | Contents |
|---|---|
| `knowledge_graph/` | The graph: `SCHEMA.md`, `INDEX.md`, `TARGETS.md`, `SOURCES.md`, typed node folders, `_templates/`, `_staged/` |
| `src/spa/` | The library and CLI: `kg/`, `sql/`, `analytics/`, `voc/`, `crawler/`, `integrations/`, `evals/`, `data/`, `rca.py`, `judge.py`, `doctor.py`, `cli.py` |
| `AGENTS.md`, `CLAUDE.md` | Routing core for every agent, and the Claude Code pointer to it |
| `skills/`, `agents/`, `commands/`, `hooks/` | Shared skills, subagents, slash commands, hooks |
| `.agents/skills/` | Generated Codex project-skill bundle; rebuild from `skills/` |
| `.claude-plugin/`, `plugin/` | Plugin manifest and marketplace; `plugin/` is generated, never hand-edited |
| `.cursor/rules/` | Cursor rules |
| `mcp_server/`, `graph/` | MCP server over the graph; graph export and visualisation |
| `eval/` | Golden prompts, trap queries, runner, scorecards |
| `config/` | `warehouse.yaml` (backend selection with `${ENV}` placeholders), `palette.yaml` (chart colours) |
| `scripts/` | Maintainer tools: Claude plugin and Codex skill builds/parity checks, scanner, crawler, freshness, VOC, Slack bridge, PR sweep, git hooks, setup |
| `tests/` | pytest suite, including a frozen copy of the demo graph in `tests/fixtures/kg/` |
| `docs/` | Guides (below) and the GitHub Pages site (`docs/index.html`) |

Generated data, caches, traces and outputs live in `$SPA_HOME` (default `~/.spa`), never in
the repository.

## Make targets

| Target | Runs |
|---|---|
| `make setup` | Create `.venv` with `$(PYTHON)` (default `python3.15`) and install `.[dev]` |
| `make data` | `spa data generate` |
| `make lint` | `ruff check .` and `ruff format --check .` |
| `make test` | `pytest -q` |
| `make kg` | `spa kg validate --strict` |
| `make scan` | `spa scan` |
| `make eval` | `make data`, then `spa eval --mode gold` and `spa eval-agent` |
| `make check` | `lint`, `test`, `kg`, `scan`, `eval` |

`PY` (default `.venv/bin/python`) picks the interpreter the other targets use.

Optional dependency groups: `stats`, `causal-ml`, `voc`, `mcp`, `graph`, `integrations`,
`google`. Install with `.venv/bin/python -m pip install -e '.[mcp,graph]'`, or
`scripts/setup.sh --extras mcp,graph`. `requirements.txt` lists the core dependencies for
tools that do not read `pyproject.toml`.

## Documentation

| Guide | For |
|---|---|
| [docs/ONBOARDING.md](docs/ONBOARDING.md) | The full walk-through: setup, first question, authoring every node type, review, validation, evals, plugin build |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the layers fit together and why |
| [docs/KG_AUTHORING.md](docs/KG_AUTHORING.md) | Writing good nodes, and the validation messages to expect |
| [docs/EXTENDING.md](docs/EXTENDING.md) | Building your own solution on the template |
| [docs/SETUP_WAREHOUSE.md](docs/SETUP_WAREHOUSE.md) | Implementing and configuring a warehouse backend |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Error messages and their fixes |
| [docs/SECURITY.md](docs/SECURITY.md) | Read-only controls, credentials, publishing safely |
| [docs/ROADMAP.md](docs/ROADMAP.md) | What is planned and what is out of scope |
| [docs/integrations/LANGEXTRACT.md](docs/integrations/LANGEXTRACT.md) | Verify LangExtract character-span integrity with a local, dependency-free check |
| [docs/integrations/TRACE_BENCH_CONTEXT.md](docs/integrations/TRACE_BENCH_CONTEXT.md) | Evidence-gated tool-output compression (TraceBench / Headroom trend) |
| [STYLE_GUIDE.md](STYLE_GUIDE.md) | Writing, code and KG conventions |
| [docs/onboarding.html](docs/onboarding.html), [docs/cheatsheet.html](docs/cheatsheet.html) | Offline HTML versions of the guide and a one-page command reference |

## Contributing

1. Branch from `main`, and install the git hooks once: `bash scripts/git_hooks/install.sh`.
2. Make the change. Follow [STYLE_GUIDE.md](STYLE_GUIDE.md). If you change `skills/`, rebuild
   both the Codex bundle (`.venv/bin/python scripts/build_codex_skills.py`) and the Claude
   plugin (`.venv/bin/python scripts/build_plugin.py`). Rebuild the Claude plugin for changes
   to commands, hooks, `src/spa/`, the graph or `AGENTS.md`.
3. Run `make check`. It must pass, and `spa scan` must report 0 findings.
   Run `make skill-security` to scan every source skill with the pinned static SkillSpector gate.
4. Add a line to [CHANGELOG.md](CHANGELOG.md) under "Unreleased", and open a pull request.

Knowledge graph changes follow the same path: edit or approve nodes, run
`spa kg validate --strict` and `spa kg index`, and commit the node with `INDEX.md`.

Report security problems privately (see [docs/SECURITY.md](docs/SECURITY.md)).

## License

MIT (see [LICENSE](LICENSE)). The Acme Support company, its data and its people are
fictional.
