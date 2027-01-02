# Changelog

## 2027-01-02

- Require local Ollama answers to reference SQL row fields before they show numeric result values. Replace references with exact field values, show a fixed response for unsupported numbers, and fail those records in the local evaluation score.
- Make `spa doctor` warn when an installed LightGBM version is in the current high-severity affected range. Keep unknown and pre-release versions unverified; make no network requests.
- Keep free-text SkillEvaluator failure reasons out of portable AutoFA cards. Preserve the structured finding pattern and use a fixed failure summary.
- Make the successful SkillEvaluator report-mapping test self-contained. Fresh checkouts no longer skip it while waiting for a local generated report.
- Follow Git-detected renames in committed knowledge-graph node history, including `--as-of` lookups. State that copied nodes and renames Git cannot identify are not joined.
- Remove native SkillEvaluator free-text failure details from portable public summaries. Keep structured finding IDs and severity.
- Improve `kg-resolver` skill discovery and onboarding: state its trigger early, and document prerequisites, troubleshooting, and scope limits. Add capability and icon metadata to the Codex plugin, then rebuild all bundles so they include current sources.
- Reject non-finite, negative, boolean, and oversized cache TTL and BigQuery timeout values with clear configuration errors.
- Reject Codex skill bundles with missing or invalid author and searchable tag metadata. This applies the tested discovery contract at the packaging boundary, too.
- Add author and searchable topic tags to all 25 portable skills, and test the metadata contract. Document the separate Python 3.12 evaluator install so SkillEvaluator does not require changing the project Python 3.15 environment.
- Use Snowflake Connector's current `request_timeout` option instead of deprecated `network_timeout`. Keep support for existing `network_timeout_s` config values.

## 2027-01-01

- Add an optional Snowflake adapter with environment-backed settings, configured timeouts, bounded result batches, safe error messages, doctor checks, tests, and install guidance. Lock `snowflake-connector-python` 5.4.0 as an optional extra.
- Correct the Make target reference so the documented setup default matches Python 3.15.

- Include bounded printable MinerU source type, producer version, parse tier, and parse mode in local parse-audit reports when supplied by Middle JSON. This supports run comparison without exposing document content or adding a MinerU dependency.
- Rebuild the generated plugin and Codex plugin bundles from current sources. Installed copies now include UTC relative-date handling, committed knowledge-graph history, and the updated MinerU audit fields.
- Resolve implicit relative date windows against the UTC calendar date so host timezone does not change query boundaries.
- Add read-only `spa kg history` to inspect committed versions of a knowledge-graph node, including source IDs and `last_verified` metadata. Add an as-of commit lookup, bounded output, JSON support, and tests. The command does not expose prior node text or treat Git dates as business-effective dates.
- Make `spa kg history --as-of` use explicit UTC day boundaries so the same query returns the same snapshot on machines in different timezones.
- Skill-ablation reports now include a separate prompt-and-seed bootstrap interval when the run has at least 10 prompts and 10 seeds. The report keeps the seed-only interval and explains the limits of both estimates.

- Rebuilt both generated agent bundles after OSSIE importer changes. Their packaged importer and validator now match the reviewed source files.
- Preserve OSSIE alternate unique keys on import and export, and use declared unique keys when the exporter infers relationship cardinality.
- Reject nonportable extensions that the OSSIE importer cannot preserve, and report other unsupported field metadata.
- Roll back drafts from an OSSIE import batch when a later staging write fails.

## 2026-12-31

- Added a second-pass OSSIE relationship importer. It stages equality joins as KGA table-update drafts after the referenced tables are approved, checks every referenced field and source, and reports relationship names and cardinality that KGA cannot preserve.
- Added an offline Apache Ossie import command that stages supported datasets and KGA metric
  definitions for review. It rejects duplicate YAML keys, computed fields, model-level metrics,
  and identifier conflicts. Relationships require a second pass after referenced table approval
  because per-node validation cannot resolve staged targets.
- Regenerated both installable plugin bundles so the command is available in each distribution.
- Restrict discover-helper subprocess environments to basic operating-system settings and the explicit import root. Do not pass unrelated caller credentials to sibling checkouts.
- Pin each approved SkillSpector suppression to its finding, source location, fingerprint, and review reason; a matching count alone no longer passes the gate.
- Clarified that the 70 SkillSpector reference caveats include package paths and runtime placeholders.
- Added an optional SkillSpector 2.14.0 static gate for all 25 source skills. It fails on
  incomplete scans and new findings, and records two exact, reviewed context findings.
- Corrected the documented skill count from 24 to 25.
- Added a top-level README summary and links for the paired local SQL-skill ablation, with its sample size and limits.
- Added a read-only Open Code Review integration guide that supplies bundled metric contracts through an allowlisted MCP connection.
- Documented the unpatched LightGBM advisory in the optional EconML extra and the affected model-loading use case.
- Applied the project formatter to four existing files so Ruff's format check passes.
- Updated an RCA judge attack test to target the current joint-dimension output and avoid a stale text pattern.
- Regenerated the 334-file installable plugin and 323-file Codex plugin bundles from source, including TinyASR, MinerU, BigQuery, and other current changes.
- Bundle a local read-only MCP server with the Codex plugin. Keep draft-writing tools disabled, require a local executor, verify the packaged launcher, and document the first-run MCP SDK install.

## 2026-12-30

- Validate that a TinyASR VOC database destination is writable before starting transcription, and report database write failures as clear CLI errors.
- Clarified that root-cause contribution shares across dimensions can overlap, and rendered joint drill-down labels with a clear separator. Documented the optional graph extra beside its setup command.

## 2026-12-20

- Add opt-in analyst coaching with one-question-at-a-time practice, guided hints, synthetic examples, and evidence-based skill checks. Keep normal analysis and data safety gates in place.

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## 2027-01-01

### Fixed

- Stop local model evaluation and SQL skill ablation before they write results when the knowledge
  graph is empty or any graph node fails to load. This prevents false benchmark results when the
  resolver cannot reach SQL generation. Exclude and report SQL ablation prompts that the resolver
  marks for clarification or as unavailable, because those prompts never call the SQL model stage.

## Unreleased

### Added

- Add an optional, offline TinyASR CLI adapter that imports one local recording into a new
  isolated DuckDB VOC corpus. Document model caching, privacy, review, and package licensing.

### Fixed

- Updated `uv.lock` to include the declared BigQuery extra so `uv sync --locked` accepts
  the project dependency set.

### Changed

- Remove the hosted SkillEvaluator workflow. Keep the catalog, matrix, and portfolio checks local.

### Added

- `spa kg change-impact --base REF` to map changed or deleted SQL to documented table and
  metric nodes. The local, read-only report marks parser fallbacks and states its static-lineage
  limits.

- An optional PostgreSQL warehouse adapter with read-only transactions, server-side
  statement timeouts, server-side cursors, and bounded row and byte results. Install the
  `postgres` extra and configure its DSN through an environment variable.

- Acme **causal DAG** starter: `causal-dag` (tables, mermaid, evidence log),
  `causal-analysis-workflow`, and `causal-method-selector`; resolver Tier 4 methodology refs;
  golden eval cases `tier4_significant_fcr` and `tier4_causal_staffing`.
- `AGENT_QUICKSTART.md` and `docs/TEMPLATE_PARITY.md` (public vs internal workflow map).
- `docs/PUBLISH.md`, `scripts/verify_publish_ready.py`, and `make publish-check` for the
  pre-push gate.
- Codex project-skill packaging generated from the shared `skills/` sources, with local parity
  checks alongside the Claude plugin bundle.
- `.claude/settings.json` so Claude Code loads repo hooks without the plugin bundle.
- `docs/MAINTAINER_SCOPE.md` for optional planned-work references in parity checks.
- Resolver support for `yesterday`, `last month`, and Sunday-based `week to date` periods.
- Resolver support for year-over-year comparisons expressed with bare years.
- Resolver support for `last week` and week, month, quarter, and year-to-date windows.
- Optional localhost-only Ollama evaluation, with a saved resolver artifact, guarded SQL
  execution, JSONL model answers, and the existing golden scorecard.
- `customer_reach`, a distinct-customer metric, plus support-contact and year-period resolver
  phrases used by the live evaluation set.

### Changed

- Reporting weeks are **Sunday through Saturday** (`spa.periods`, KG `operating-calendar`).
- Quality checks run locally through `make check`; this repository contains no GitHub Actions
  workflow files.
- Maintainer planning files removed from the tree (archived outside the repo before publish).

### Security

- Hardened KG freshness probes, SQL guard, Slack approval, Neo4j Cypher planning, VOC index
  format, and archive writes (see project tests under `tests/test_*security*` patterns).

## 0.1.0

First public release of the template, with the fictional Acme Support domain.

### Knowledge graph

- Typed markdown nodes, one per file, with the type set by directory: metric, table,
  segment, dimension, dimension-value, sql-pattern, lexicon, entity, vendor,
  business-context, analysis-pattern, analytical, data-incident, finding, reference.
- 122 Acme Support nodes: 6 metrics, 4 tables, 5 segments, 6 dimensions, 10 SQL patterns,
  lexicon with acronym collisions, 34 dimension values, business context, vendors, six
  domains, methodology, findings, data incidents, a contact-driver taxonomy and friction
  points. `TARGETS.md` with monthly targets and intention-to-target bands; `SOURCES.md`.
- `SCHEMA.md` and a validator (`spa kg validate`, `--strict`, `--fail-stale`, `--files`):
  required fields, enums, id rules, cross-references, canonical headings, and every SQL
  pattern checked by the guard and the query contract. Generated `INDEX.md` (`spa kg index`).
- A `_template.md` for every node folder and templates in `_templates/`.

### Query path

- Deterministic resolver gate (`spa kg resolve`): metrics, segments, dimensions, filters,
  windows, grain, tiers 1 to 4, tables and join keys, mandatory filters, overlapping data
  incidents and prior findings, and clarifying questions instead of guesses.
- Read-only SQL guard on the sqlglot syntax tree: one `SELECT`, no write nodes, no file, URL
  or settings functions, no locking reads.
- Query contract driven by table nodes: documented tables only, mandatory filters as
  top-level `AND` conditions per scope and join kind, column checks with spelling hints, and
  known-literal warnings.
- Metric SQL builder from node definitions (`spa metric`), with segments, dimensions,
  filters, grains and join paths.
- Result cache outside the repository, keyed by normalised SQL and the data's identity
  (`spa cache clear`); retries for transient errors; optional JSONL or OpenTelemetry tracing.
- Backends: DuckDB (read-only, external access off, timeout) and stubs for Databricks,
  Snowflake, BigQuery and Postgres, configured in `config/warehouse.yaml` with `${ENV}`
  placeholders; `register_backend` for your own adapter.
- Schema drift against the warehouse (`spa kg drift`) and table drafts from live metadata
  (`spa kg draft-table`).

### Analysis and quality

- Root cause analysis (`spa rca`): significance test, data-incident and volume checks,
  exact rate/mix decomposition per reachable dimension, joint drill-down, and an evidence file
  for the judge (`--out`).
- Statistics (significance, confidence intervals, change detection, forecasting) and causal
  estimators (difference in differences, event study, staggered DiD, propensity score
  matching, IV/2SLS, double machine learning, sensitivity). Every causal estimator refuses
  to run without a confirmed Modeling Brief.
- Data-quality checks, forward-window helpers, and a business review against targets with
  intention-to-target bands.
- Voice of customer: synthetic transcripts, TF-IDF search (optional embeddings), trending
  and friction-point monitoring.
- Deterministic L1 judge (`spa judge`): required sections, SIGNAL lines, valid ranges,
  grounding against evidence, locked computed sections, and checked `## Notes`.

### Curation

- Staged drafts in `knowledge_graph/_staged/` with a `staging:` block, reviewed with
  `spa kg review` (list, diff, approve, reject, reindex). Approval validates the draft,
  refuses `TODO` placeholders and regenerates `INDEX.md` and `KG_PENDING_COMMITS.md`.
- `spa new-domain` scaffolds a subject area under `knowledge_graph/domains/`.
- Repository crawler that stages table and SQL-pattern drafts from SQL models, with a
  manifest for incremental runs.
- Freshness, frontmatter audit and fix, index count and node enrichment scripts.

### Agent layer and packaging

- `AGENTS.md` routing core with tiers, skills and policies; `CLAUDE.md` pointer.
- 24 skills, `analyst` and `specialist` subagents, 5 slash commands.
- Hooks: mutating-SQL guard for shell commands, and a session-start hook that creates a
  scratch directory and injects the routing core.
- Cursor rules: routing core, warehouse access, document workflow.
- Claude Code plugin bundle built deterministically into `plugin/`, with a manifest of
  hashes, a parity check against the sources, and a launcher that manages its own virtual
  environment.
- MCP server over the graph with a markdown backend and an optional Neo4j backend, plus
  migration, validation and diagnosis scripts; graph export and an offline HTML view.
- Approval-gated Slack bridge and a label-gated pull request review sweep.

### Evals, tooling and docs

- Golden SQL, trap and RCA prompts (`spa eval`), and resolver, SQL result match and RCA
  suites for a live agent function (`spa eval-agent`), with a no-model baseline.
- Leak scanner with generic rules and a private denylist kept outside the repository
  (`spa scan`).
- `spa doctor`, `scripts/setup.sh`, git hooks, pre-commit configuration, CI workflow.
- Guides: onboarding (markdown and HTML), cheatsheet, architecture, authoring, extending,
  warehouse setup, troubleshooting, security, roadmap, style guide.
