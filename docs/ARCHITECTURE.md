# Architecture

The template rests on one idea: **the model plans and explains; the knowledge graph defines;
deterministic code computes and enforces.** A language model is good at turning a vague
question into a plan and at explaining a result. It is bad at remembering that a table holds
QA traffic, that a literal is lowercase, or that a blended rate moved because of mix. Those
facts live in the knowledge graph, and code makes them impossible to skip.

## Layers

### 1. Knowledge graph (`knowledge_graph/`)

Markdown files with YAML frontmatter, one node per file, typed by the directory they live in
(`core/metrics/fcr_rate.md` is a `metric`). Markdown keeps the graph reviewable in a pull
request, diffable, and readable by any agent with file access.

The frontmatter is machine-readable and drives the code:

- **Metric** nodes hold the SQL expression (`numerator`, `denominator`), unit, direction,
  `valid_range` (impossible values) and `typical_range` (surprising values), minimum volume,
  date column, and the words people use for it (`aliases`).
- **Table** nodes hold the canonical alias, grain, documented columns, `mandatory_filters`,
  `known_literals` and `joins`.
- **Segment**, **dimension** and **lexicon** nodes map business words to filters and columns.
- **Data incidents** and **findings** are dated, so the resolver can attach them to any
  question whose window they overlap.

`spa kg validate` enforces `SCHEMA.md` during local checks: required fields, enums, id rules,
every reference resolving, and every SQL pattern passing the query contract. Run `make check`
before opening a pull request; GitHub Actions are disabled for this repository.

### 2. Resolver (`spa.kg.resolve`): the mandatory gate

Before any SQL, the question is resolved into a structured artifact: metrics, segments,
dimensions, dimension-value filters, date window, grain, tier, the tables and join keys
involved, the mandatory filters on those tables, overlapping data incidents and prior
findings. Words the warehouse cannot answer (a lexicon node with `means: unavailable`) are
flagged rather than approximated, and a missing metric or period produces a clarifying
question rather than a guess.

It is deterministic on purpose: the same question always resolves the same way, it is
cheap, and it can be tested (`eval/resolver_golden.yaml`).

Tiers decide how much machinery a request gets:

| Tier | Shape | Path |
|---|---|---|
| 1 | Definition ("what is FCR?") | Read the node. No SQL. |
| 2 | One metric, optionally one segment or filter | One query. |
| 3 | Breakdown, comparison, review, root cause | Several queries, decomposition, judge. |
| 4 | Significance, forecast, causal estimate | Statistics on top of tier 3. |

### 3. SQL path (`spa.sql`)

Every query the agent writes goes through one function, `spa.sql.executor.run_sql`.
(Maintainer tooling that reads warehouse metadata, such as `spa kg draft-table` and
`spa kg drift`, applies the guard but not the contract.)

1. **Guard** (`guard.py`): parse with sqlglot; allow exactly one `SELECT`/set operation;
   reject any write node anywhere in the tree (including inside CTEs) and functions that
   read files or system state. Keyword matching would flag a column named `update_date` and
   miss a write hidden in a subquery; the syntax tree does neither.
2. **Contract** (`contract.py`), per SELECT scope (each subquery, CTE body and UNION
   branch): every table read must be documented; every documented mandatory filter must be a
   top-level `AND` condition where the table is read (in `WHERE`, or in a join's `ON` when that
   join removes the rows: inner joins, the joined table of a LEFT join); constructs it cannot
   analyse are rejected rather than trusted. String literals are checked against
   `known_literals` and alias-qualified columns against the documented columns. Errors block;
   warnings travel with the result.
3. **Cache** (`cache.py`): keyed by SQL normalised outside string literals (so `'Chat'` and
   `'chat'` never share an entry), stored as JSON with dtypes, outside the repo.
4. **Backend** (`backends.py`): DuckDB for the demo, opened read-only with external access
   disabled, a query timeout, a 100,000-row result limit, and a 32 MiB estimated in-memory
   result limit. The byte estimate includes deep Python object sizes. Oversized results fail
   instead of being silently truncated. PostgreSQL also runs in a read-only transaction with a
   server-side statement timeout and cursor. BigQuery applies a maximum bytes-billed cap, query
   timeout, and the same result limits. Snowflake applies login, network, and query timeouts with
   the same result limits; its configured role must have read-only privileges. Databricks remains
   a stub. Settings come from `config/warehouse.yaml` with `${ENV}`
   placeholders, and `register_backend` plugs in your own adapter
   (see [SETUP_WAREHOUSE.md](SETUP_WAREHOUSE.md)). Transient connection errors are retried
   with backoff; SQL and contract errors never are.
5. **CLI output** (`cli.py`): SQL and metric results are formatted to a temporary file before
   stdout. Output above 256 KiB fails without writing a partial result. Raise the limit with
   `--max-output-bytes` when a larger result is needed. `spa sql --out FILE` writes the complete
   formatted result to a new local file and prints only its row count, byte size and path. It
   never replaces an existing path, including a symlink.

The **builder** (`builder.py`) writes standard metric SQL from the nodes: the metric's
expression, the segment's filter, each dimension's column, a breadth-first join path
between their tables, and every joined table's mandatory filters. Because it is generated
from the same nodes the contract checks, builder SQL always passes the contract.

### 4. Analysis (`spa.rca`, `spa.analytics`)

`spa rca` follows the `rca-rate-mix` analysis pattern node:

1. **Is it real?** Two-proportion z-test for rates; Welch's t-test on daily values for
   means and counts. Below significance, it stops and says so.
2. **Is it data?** Overlapping data incidents and a large per-day volume drop become caveats.
3. **Rate or mix?** For each dimension reachable from the metric's table, an exact
   rate/mix (shift-share) decomposition. Dimensions are ranked by how much of the change
   their top slice explains *beyond its share of volume*, so a slice that is merely large
   does not win. When mix explains most of the change across a dimension, that is reported
   as a mix effect for the dimension rather than blamed on one slice.
4. **Localise.** The top two dimensions are decomposed jointly to find the cell that moved.

Every number in the report comes from a query it ran, and the queries are kept, so the
judge can check grounding.

### 5. Quality gate (`spa.judge`)

The L1 judge is deterministic and runs on every deliverable: required sections in order
(the list in `judge.py` mirrors the `output-format-spec` node; change both together),
parseable `SIGNAL` lines naming known metrics and segments, values inside each metric's
`valid_range`, and direction words that agree with the SIGNAL. Given the evidence file
`spa rca --out` writes, it also checks every number in the Answer and Evidence sections
against the evidence (sign and printed precision respected), and checks structure against
the analysis: the Answer's headline (`<metric> went <up|down> from <baseline> to <current>`)
must match the change and its significance, Evidence values must sit in the right window,
named drivers and p-values must be the ones computed, and the SIGNAL's value and direction
must match. The RCA evidence file also stores the computed sections (Answer, Evidence, Method,
Caveats, SIGNALS); the judge fails a report in which any of them was edited. Other report
producers use the same `locked_sections` evidence field, so business reviews can use the gate
without RCA-specific facts. Agents put narrative in an optional `## Notes` section; available
evidence and facts are checked, and the verdict flags it for L2 review.
A FAIL means fix the report, not add a caveat.

### 6. Curation (`spa.kg.review`)

The agent never edits live nodes. It stages a complete proposed node under
`knowledge_graph/_staged/` with a `staging:` block (change type, target path, evidence,
date). A person runs `spa kg review --diff` and `--approve`, which validates the draft
against its target type before writing it. `KG_PENDING_COMMITS.md` is a generated index of
the queue.

### 7. Agent layer

`AGENTS.md` is the routing core every agent reads: tiers, skills, and the operational
policies above stated as rules. `skills/` holds one `SKILL.md` per capability (25 of them:
resolver, SQL, metrics, RCA, orchestration, judge, contribute, statistics, causal, VOC,
business review and more). `hooks/` blocks mutating SQL at the tool-call level, a second
line of defence behind the guard, and injects the routing core at session start. `agents/`
defines an analyst subagent (one workstream each) and a specialist (statistics, tier 4 only).
`commands/` holds the slash commands (`/spa`, `/spa-doctor`, `/spa-contribute`,
`/spa-external-contribute`, `/spa-pr-review-sweep`). Cursor reads `.cursor/rules/`.

Tier 4 work is gated twice: the routing core requires a Modeling Brief that the user
confirms, and every estimator in `spa.analytics.causal` refuses to run without a confirmed
`ModelingBrief` object. The resolver artifact lists **Methodology (Tier 4)** nodes;
agents read `methodology/analytical/causal-dag.md` for confounders, mediators, and the
append-only evidence log before locking the brief (`causal-analysis-workflow`,
`causal-method-selector`, `significance-policy`).

### 8. Packaging and access

- **Plugin bundle** (`scripts/build_plugin.py` into `plugin/`): skills, commands, hooks,
  subagents, the whole knowledge graph, the library as `lib/spa/`, the evals and the config,
  with a launcher that creates its own virtual environment under `$SPA_HOME/venv`. The build
  is deterministic; `scripts/check_plugin_parity.py` rebuilds into a temporary directory and
  fails on any difference, and checks that every path, module, `spa` subcommand and slash
  command a skill mentions exists. `.claude-plugin/marketplace.json` lists the bundle.
- **MCP server** (`mcp_server/`): the graph as tools, with `kg_get_metric_context` returning
  everything needed to write a metric query in one call. The markdown backend reads the
  repository; the optional Neo4j backend is a disposable cache rebuilt from it. Writes go
  through `kg_stage_draft`, which only writes `_staged/`. One edge definition feeds the MCP
  store, the Neo4j migration and `graph/`.
- **Python API**: `spa.sql.executor.run_sql(sql)` returns a `QueryResult` whose `.df` is a
  pandas DataFrame, with the same guard and contract as the CLI.

### 9. Supporting components

- **Voice of customer** (`spa.voc`, `scripts/voc_query.py`): search, trending and
  friction-point monitoring over a transcripts table; TF-IDF by default, optional local
  embeddings with the `voc` extra, or hybrid TF-IDF/embedding results fused with reciprocal
  rank fusion. Counts still come from queries.
- **Crawler** (`spa.crawler`, `scripts/crawl_github.py`): reads SQL models from a local path
  or a public repository and stages table and SQL-pattern drafts for review, with a manifest
  so re-crawls are incremental.
- **Change impact** (`spa.kg.change_impact`): compares a local working tree with a Git base,
  parses changed SQL and Python-with-SQL, and maps static table references to documented
  metrics. It is a review aid, not proof of complete lineage or a metric change.
- **Freshness and maintenance** (`spa.kg.freshness`, `scripts/`): stale nodes and tables,
  stale findings, index counts, frontmatter audits, schema enrichment.
- **Delivery** (`scripts/slack_bridge.py`, `spa.integrations`): dry run by default; sending
  needs an approval token derived from the exact payload.

## Data locations

Nothing generated lives in the repo. `$SPA_HOME` (default `~/.spa`) holds the demo
warehouse and its ground truth, the query and schema caches, traces, eval scorecards,
per-session scratch directories, the plugin's virtual environment and outputs. The ground
truth sits next to the database, never inside it, so an agent with SQL access cannot read
the answer key.

## Evaluation

- `spa eval` runs `eval/golden.yaml`: gold SQL with value checks, plus trap queries (a
  missing filter, a wrong literal, a fan-out join) that must be caught.
- `spa eval-agent` scores a live agent function `(question, graph) -> SQL` on
  `eval/resolver_golden.yaml`: resolver accuracy, result-set match against gold SQL, and RCA
  against the planted anomalies. The default agent, `spa.evals.baseline:answer`, is the
  resolver plus the builder with no language model. It is the floor an LLM agent must beat,
  and the golden set is a regression floor, not a hard benchmark: extend it with questions
  your users actually ask.
