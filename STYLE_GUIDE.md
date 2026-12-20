# Style guide

Conventions for everything in this repository: prose, code, knowledge graph nodes, skills and
deliverables. When a rule here conflicts with a check in the code (`ruff`, `spa kg validate`,
`spa judge`), the check wins; fix this page.

## Writing

**Audience.** Write for a capable colleague who has never seen the repository: an analyst
for nodes and reports, an engineer for code and docs.

**Plain English.**
- Short sentences, active voice, present tense: "The contract rejects the query", not "The
  query will be rejected by the contract".
- One idea per paragraph. Lead with the point; reasons follow.
- Use the words the code uses. A "table node", "mandatory filter", "staged draft" and
  "resolution artifact" are the same things everywhere.
- Spell out an abbreviation the first time on a page: "first-contact resolution (FCR)".
- No emojis, no exclamation marks, no marketing words ("powerful", "seamless", "simply").
- British or American spelling is fine; be consistent within a file.

**Be true.** Every command, path, flag and output in a document must match the code. Run the
command before you document it, and copy real output rather than paraphrasing it. If
behaviour changes, update the docs in the same pull request.

**Formatting.**
- Markdown, wrapped at about 95 characters.
- Sentence-case headings. `#` once per file.
- Backticks for anything you could type or grep: commands, paths, ids, field names,
  literals.
- Tables for short, comparable facts; prose for explanations. Do not put paragraphs in table
  cells.
- Fenced code blocks with a language (`bash`, `yaml`, `sql`, `python`, `text`).
- Links are relative paths inside the repository.

**Placeholders.** Use angle brackets (`<table>`, `<your-fork-url>`) and `example.com` hosts.
Never write a real hostname, account id, token, email address or person's name, even as an
example. `spa scan` enforces part of this.

## Code

**Python.**
- Python 3.13–3.15, `from __future__ import annotations` at the top of modules.
- `ruff` is the linter and formatter (version pinned in the `dev` extra): line length 100,
  rules `E`, `F`, `I`, `UP`, `B`. Run `.venv/bin/python -m ruff format .` and
  `.venv/bin/python -m ruff check .` before committing.
- Type hints on public functions. Dataclasses for structured results.
- Module docstrings say what the module is for and any rule a reader must not break.
  Comments state constraints the code cannot show; they do not narrate the next line.
- Errors are `spa.errors` subclasses with messages that say what to do next
  ("Run `spa data generate` first."). The CLI prints them as one `error:` line.
- Optional dependencies are imported lazily, inside the function that needs them, and fail
  with an install hint (`spa.analytics.optional_import`). Core imports stay at
  `duckdb`, `pandas`, `numpy`, `pyyaml` and `sqlglot`.
- Paths come from `spa.paths`. Analysis commands never write into the repository; only the
  knowledge graph curation commands (`spa kg review`, `spa kg index`, `spa new-domain`,
  staging) and maintainer generators do.
- Every query goes through `spa.sql.executor.run_sql`. Never open a warehouse connection
  elsewhere.

**Tests.**
- pytest, one test file per module or script (`tests/test_<area>.py`).
- Use the `spa_env` fixture in `tests/conftest.py`: a temporary `SPA_HOME`, the DuckDB
  backend, and the frozen demo graph in `tests/fixtures/kg/`. Tests never touch the network
  or your home directory.
- A bug fix comes with a regression test that fails before the fix.

**Shell scripts.** `#!/usr/bin/env bash`, `set -euo pipefail`, a usage comment at the top,
`--help` that prints it.

**Generated files.** `plugin/`, `hooks/routing-core.md`, `knowledge_graph/INDEX.md` and
`KG_PENDING_COMMITS.md` are generated. Change the source and rerun the generator
(`scripts/build_plugin.py`, `scripts/build_routing_core.py`, `spa kg index`,
`spa kg review reindex`).

## Knowledge graph nodes

**One concept per node**, under about 400 lines. Link related nodes with `related` instead of
repeating them.

**Ids.**
- Metrics, tables, segments, dimensions: `snake_case` matching the warehouse vocabulary
  (`fcr_rate`, `aht_minutes`, `contacts`, `plan_tier`).
- Everything else: `kebab-case` (`rca-rate-mix`, `vendor-partner-b`, `survey-gap-2025-12`).
- Findings and incidents: date-prefixed filename, undated id
  (`2025-08-25-partner-b-chat-fcr-drop.md`, id `partner-b-chat-fcr-drop`).
- Never rename an id that other nodes, evals or skills reference without updating them in
  the same change.

**Frontmatter.**
- Field order: `id`, `title`, `type`, `last_verified`, `related`, then type fields in the
  order of the template.
- `title` says what the thing is and, for tables, the grain: "Contacts (one row per customer
  support contact)".
- `related` holds bare ids in flow style: `[contacts, channel]`.
- Joins use `condition:`, never `on:` (YAML reads a bare `on` as `true`).
- SQL expressions use the table's canonical alias (`c.`, `a.`, `cu.`, `s.`).
- `last_verified` is the date someone checked the node against the data, not the date it was
  last edited.

**Bodies.**
- Use the canonical headings for the type (`TYPE_HEADINGS` in `src/spa/kg/taxonomy.py`), in
  that order, then any extra sections.
- `## Definition` is one plain sentence a new analyst can check against the SQL.
- `## Caveats` are bullets, each one a thing that silently produces a wrong number.
- Numbers in nodes are approximate and say so ("about 37%"), with the period they describe.
  Exact numbers belong in query results.
- Point at other nodes by id in backticks (`partner-b-chat-fcr-drop`) rather than repeating
  their content.

**Metrics.** State the direction and both ranges. `valid_range` is what is impossible;
`typical_range` is what is normal. Write `aliases` from words people actually used.

**Tables.** State the grain. Every filter that changes the answer when forgotten goes in
`mandatory_filters` with a `reason`. Every coded column gets `known_literals`.

**Findings.** Lead with the conclusion and the numbers, then the evidence (the queries or
commands). Mark a replaced finding `superseded`; never delete it.

**Domain content stays fictional or yours.** In the public template every name, number and
company is fictional (Acme Support). In your fork, keep organisation-specific terms out of
anything you publish, and list them in your private denylist.

## Skills and agent instructions

- One `skills/<name>/SKILL.md` per capability, with `name` and `description` frontmatter.
  The description says when to use the skill, with the phrases a user would type.
- Skills call `spa` commands; they never connect to the warehouse directly.
- Every command, path and module a skill mentions must exist. `scripts/check_plugin_parity.py`
  and `tests/test_skill_dependency_claims.py` check this.
- `AGENTS.md` is the single routing core. Do not copy its rules into skills; refer to them.
  Wrap maintainer-only content in `<!-- maintainer-only -->` ... `<!-- /maintainer-only -->`,
  or end its heading with `(maintainer-only)`, so it is left out of `hooks/routing-core.md`.

## Deliverables

Analysis reports follow the `output-format-spec` node: `## Answer`, `## Evidence`,
`## Method`, `## Caveats`, `## SIGNALS`, in that order, with an optional `## Notes`.

- The Answer opens with the headline `<metric> went <up|down> from <baseline> to <current>`
  (or `moved` when the change is not significant).
- Rates as percentages with one decimal; minutes with one decimal; state the period and the
  comparison period.
- Every number comes from a query result. For `spa rca --out` reports the computed sections
  are locked; narrative goes in `## Notes`.
- `SIGNAL` lines carry the metric's current value with at least three significant digits.
- Run `spa judge` before sharing.

Charts follow the `viz` skill and `config/palette.yaml` (colour-blind-safe palette).

## Commits and changelog

- Small, focused commits with imperative subjects: "Add callback metrics to the KG".
- Commit a knowledge graph change together with the regenerated `INDEX.md`.
- Add a line under "Unreleased" in `CHANGELOG.md` for anything a user would notice.
