# Troubleshooting

Every message below is printed by the code in this repository. Search this page for the
words in your error. Start with `spa doctor`: it checks Python, dependencies, the demo
warehouse, the backend, the graph, `INDEX.md`, staged drafts, git hooks and the denylist, and
prints a `fix:` line for each problem.

The `spa` command prints errors as one line starting with `error:` and exits 1. Warehouse
errors from DuckDB or sqlglot are shortened to their first line.

## Setup

**`spa: command not found`**
The virtual environment is not on your `PATH`. Use `.venv/bin/spa`, run
`source .venv/bin/activate`, or call `.venv/bin/python -m spa.cli`.

**`make setup` fails, or installs into an old Python**
`make setup` uses `python3` unless you pass `PYTHON`. Use any installed Python 3.11+ interpreter.
For example, run `make setup PYTHON=python3.11` if Python 3.11 is installed under that name.
`scripts/setup.sh` searches for `python3.13`, `python3.12`, `python3.11` and `python3`. It stops
with `error: need Python 3.11+ on PATH (or set PYTHON=...)` if none qualifies.

**`spa-python: Python 3.11 or newer is required (set SPA_PYTHON to use a specific one).`**
The plugin launcher found no suitable `python3`. Install one, or set `SPA_PYTHON` to its path.
On first run the launcher prints `spa-python: preparing <path> (first run, or dependencies
changed)` while it builds `$SPA_HOME/venv`; that needs network access to the package index.

**`spa-python: unknown dependency group 'x'; known: [...]`**
`SPA_EXTRAS` names a group that `plugin/scripts/pyproject.toml` does not define. Use names from
the list, comma-separated.

**`` <Feature> needs the optional package '<name>'. Install it with `pip install <name>` (or the project's '[<extra>]' extra). ``**
An optional analytics feature was called without its dependency. Install the extra named in
the message, for example `.venv/bin/python -m pip install -e '.[stats]'`.

**`The MCP server needs the MCP SDK: pip install mcp`**
Install the extra: `.venv/bin/python -m pip install -e '.[mcp]'`. `python -m mcp_server
--list-tools` works without it.

**`spa doctor` warns `extra: ...  not installed` with a `pip install` hint**
These are optional. The hints name packages; the matching `pyproject.toml` extras are `graph`
(neo4j), `integrations` (boto3) and `google` (the Google client libraries).

**`<relpath> not found: run this from a source checkout of the template.`**
`spa eval` and `spa scan` call `eval/run_eval.py` and `scripts/scan_sensitive.py`, which exist
only in a clone, not in an installed package.

## Demo data

**`` Demo warehouse not found at <path>. Run `spa data generate` first. ``**
Generate it: `spa data generate`. If you did, check that `SPA_HOME` and `SPA_DEMO_DB` are the
same in both shells; the path in the message is the one being read.

**Numbers differ from the docs**
The docs use the default seed (`spa data generate --seed 7`). A different seed, or a
`--path` other than the one the backend reads, gives different data.

**`` no 'transcripts' table in <db>; create it with `python -m spa.data.transcripts` ``**
The voice-of-customer tools need a transcripts table that `spa data generate` does not write.
Run `.venv/bin/python -m spa.data.transcripts` (or `scripts/voc_setup.sh --db <path>`), then
`python scripts/voc_query.py --health-check`. `voc_setup.sh` defaults to
`~/.spa/demo/acme.duckdb` unless `SPA_DEMO_DB` or `--db` is given, so pass `--db` when you use
a custom `SPA_HOME`.

To use hybrid retrieval, install the local embedding extra with `scripts/voc_setup.sh --embeddings`
or `.venv/bin/python -m pip install -e '.[voc]'`, then run
`python scripts/voc_query.py --backend hybrid search "your question"`. Hybrid search combines
TF-IDF and embedding ranks. Its score is a ranking aid, not a probability. The first embedding
run may download model weights from the public model hub; later runs use the local cache.

## Queries (`spa sql`, `spa metric`)

**`` Missing mandatory filter on contacts: add `c.is_test = FALSE` as a top-level AND condition where `c` is read (in WHERE, or in the ON of an inner join or of the LEFT JOIN that brings `c` in) (...) ``**
The table node lists a mandatory filter and your query does not apply it where the table is
read. Add the exact predicate as an `AND` term at that level. It does not count inside an
`OR`, in a different subquery, or in the `ON` of a join that keeps all of that table's rows.
Do not remove the filter from the node to make a query pass.

**`Table <name> is not documented in the knowledge graph.`**
Every table a query reads needs a table node. Add one (`spa kg draft-table <name>`, then
review), or use a documented table.

**`` CTE `<name>` shadows the documented table of the same name; rename the CTE. ``**
Give the CTE a different name.

**`` The alias `<alias>` renames the columns of <table>; use the documented column names (rename in the SELECT list instead). ``**
Column-list aliases such as `contacts c(a, b, ...)` are rejected because they can move a
filtered column. Rename columns with `AS` in the `SELECT` list.

**`` Table function `<name>` in FROM is not allowed. ``** / **`Reading a file or URL as a table (...) is not allowed.`**
Queries read documented tables only.

**`Could not verify how <table> is read (unsupported construct such as PIVOT or SUMMARIZE); rewrite it as a plain SELECT.`**
The contract fails closed when it cannot see every place a table is read. Rewrite the
query with plain `SELECT`, `JOIN`, `GROUP BY` and `CASE`.

**`Only SELECT queries are allowed, got <KIND>.`** / **`Write operation <KIND> is not allowed.`**
The guard allows exactly one read-only statement. There is no switch to turn this off.

**`Exactly one statement is allowed, got N.`**
Send one statement per call.

**`Function <name> is not allowed.`**
The function reads files, URLs or settings, or has side effects (for example `read_csv`).

**`Locking reads (SELECT ... FOR UPDATE/SHARE) are not allowed.`**, **`<KIND> is not supported; use a plain SELECT.`**, **`A subquery must be a SELECT, got <KIND>.`**, **`Parenthesised joins are not supported; flatten the join.`**, **`SQL is nested too deeply to analyse.`**, **`Could not parse SQL: ...`**
Rewrite the query in plain SQL for the backend's dialect.

**`WARNING: '<value>' is not a known value of <column>. Did you mean '<suggestion>'?`**
The literal is not in the table's `known_literals`. The query still runs, and usually returns
no rows. Fix the case or spelling. If the value is real and new, add it to the table node.

**`` WARNING: Column `<alias>.<column>` is not documented on <table>. ``**
The column is missing from the node's `columns`. If it exists in the warehouse, document it.

**`error: BinderException: Binder Error: Table "c" does not have a column named "chanel"`**
The warehouse rejected the query (here a misspelt column). Check the table node's columns,
or run `spa kg drift` if you suspect the warehouse changed.

**`'<value>' is not a value of <dimension>; known: [...]`**
`spa metric --filter` values must be in the dimension node's `values`, exactly.

**`--filter expects dimension=value, got '<text>'`**
Write `--filter vendor=partner_b`. Repeat `--filter` for several.

**`start must be a YYYY-MM-DD date, got '<text>'`** / **`start <a> is after end <b>`**
Dates are ISO with zero padding (`2025-08-01`), and the window must run forwards.

**`'Unknown metric node: <id>'`** / **`'Unknown segment node: <id>'`** / **`'Unknown node: <id>'`**
No node with that id and type. Ids are lowercase; find them in `knowledge_graph/INDEX.md` or
with `spa kg resolve "<words>"`.

**`No join path from <a> to <b> in the knowledge graph.`**
The builder could not connect the metric's table to the segment's or dimension's table.
Add a `joins` entry to one of the table nodes.

**`Query exceeded <N>s`**
The DuckDB backend timed out (`timeout_s` in `config/warehouse.yaml`, default 60). Narrow the
window or aggregate earlier.

**A result looks stale**
Results are cached under `$SPA_HOME/cache`, keyed by the SQL and the database file's identity,
so regenerating the demo invalidates them. To be sure, use `spa sql --no-cache` or
`spa cache clear`.

## Root cause analysis and the judge

**`spa rca: error: argument --baseline: use START:END, e.g. 2025-08-04:2025-08-17`**
Windows are one argument with a colon.

**`L1 verdict: FAIL` with `[FAIL] required sections: ...`**
The report is missing headings from the output format (`## Answer`, `## Evidence`,
`## Method`, `## Caveats`, `## SIGNALS`, in that order). See the `output-format-spec` node.

**`[FAIL] at least one SIGNAL`**
Add a line such as `SIGNAL | metric=fcr_rate | segment=all | direction=down | value=0.6682`
under `## SIGNALS`.

**`[FAIL] numbers grounded in evidence: <number>`**
A number in the report is not in the evidence file. Use the value the analysis printed.

**`[FAIL] headline unchanged from the analysis: computed sections are locked; write narrative in ## Notes`**
For a report written by `spa rca --out`, the Answer, Evidence, Method, Caveats and SIGNALS
sections are locked. Leave them as generated and put your explanation in a `## Notes`
section. Notes are grounded and contradiction-checked, and flagged for L2 review.

**`[FAIL] headline direction and values match the analysis: ...`**, **`[FAIL] 'from X to Y' reads baseline to current: ...`**
The headline must read `<metric> went <up|down> from <baseline> to <current>` with the
analysis's values.

**`[--] numbers NOT checked against evidence (no evidence given)`**
The judge found no `<report>.evidence.json` next to the report, so it checked structure only.
Pass `--evidence FILE`, or use `--require-evidence` to make a missing file an error
(`--require-evidence: no evidence file, so numbers cannot be checked.`).

**`Evidence file not found: <path>`**, **`Evidence file is not valid JSON: ...`**, **`` Evidence `numbers` must be a list of numbers. ``**
Regenerate the evidence with `spa rca ... --out <report>`; do not edit it by hand.

## Knowledge graph

Validation messages and their fixes are listed in
[KG_AUTHORING.md](KG_AUTHORING.md#things-that-fail-validation). The common ones:

| Message | Fix |
|---|---|
| `` type `X` does not match directory type `Y` `` | Move the file, or correct `type` |
| `` missing required field `<field>` `` | Add it; required fields per type are in `knowledge_graph/SCHEMA.md` |
| `` id `<id>` breaks the id rule for <type> (file `<name>`) `` | Lowercase letters, digits, `_` and `-`; equal to the filename |
| `` `related` entry `<x>` must be a bare node id, not a path or link `` | Write `contacts`, not `core/tables/contacts.md` |
| `` `related` references unknown node `<id>` `` | Fix the id or create the node |
| `` `<field>` is `<value>`; allowed: ... `` | Use one of the listed enum values |
| `` `valid_range` must be [low, high] numbers with low < high `` | `valid_range: [0, 1]` |
| `` each join needs `table` and `condition` (not `on`: YAML reads it as true) `` | Rename `on:` to `condition:` |
| `sql block N: Missing mandatory filter on ...` | Add the filter to the SQL pattern |
| `` missing heading `## <name>` `` (WARNING; fails with `--strict`) | Add the canonical heading for the type |
| `STALE ... last verified N days ago` | Re-check the node and update `last_verified`; fails only with `--fail-stale` |
| `` knowledge_graph/INDEX.md is out of date: run `spa kg index` `` | Run it and commit `INDEX.md` |
| `missing YAML frontmatter`, `invalid YAML: ...`, `frontmatter is not a mapping` | Fix the block between the `---` lines |
| `no such file(s): ...` / `none of the given files is a knowledge graph node` | `--files` takes node paths; `README.md`, `INDEX.md` and `_`-prefixed files are not nodes |

**`Draft does not validate:` followed by `ERROR` lines**
`spa kg review --approve` refuses an invalid draft. Typical lines:
`fill in the TODO placeholders first: grain, columns.customer_id, ...`,
`` id `<id>` already exists at <path> `` (use `change_type: update` with that path, or a new id),
`change_type is new but <path> already exists`, `<path> does not exist to update`,
`target_node must be a relative path inside the KG`,
`missing staging fields: ...`.

**`"No staged draft with id '<id>'"`**
`spa kg review` lists the ids it can see. Drafts in `_staged/_rejected/` and files starting
with `_` are not listed.

**`<path> already exists`** / **`Domain names are lowercase letters, digits and hyphens.`**
From `spa new-domain`. Pick a new, lowercase name.

**`spa kg drift` reports `cannot read from warehouse: ...`**
The table node's `full_name` does not exist in the current backend, or the backend is not
configured.

## Warehouse backends

**`The <name> backend is a stub. Unset settings: ... Implement StubBackend.query for <name> in src/spa/sql/backends.py using <client>; ...`**
You selected a cloud backend that has no implementation yet, and the listed environment
variables are empty. See [SETUP_WAREHOUSE.md](SETUP_WAREHOUSE.md).

**`Unknown backend '<name>'. Choose from [...]`**
`SPA_BACKEND` or `backend:` in the config names a backend that is neither built in nor
registered. Check the spelling, or import the module that calls `register_backend` first.

**The tests pass but my backend is never used**
By design. `tests/conftest.py` pins the DuckDB demo and clears `SPA_*` variables, so
`make check` stays green whatever your configuration says. Check your backend with
`spa sql --sql "SELECT 1 AS ok"`.

## Agents and hooks

**`Blocked by guard_mutating_sql: <reason>. This agent is read-only. ...`**
The Claude Code hook stopped a shell command that contained mutating SQL. Rewrite the query
as a `SELECT` and run it through `spa sql`.

**The agent answers from general knowledge or skips the resolver**
Check that it loaded `AGENTS.md`: Claude Code reads `CLAUDE.md` (which points to it), Cursor
applies `.cursor/rules/data-agent.mdc`, and the plugin injects `hooks/routing-core.md` at
session start. `python scripts/build_routing_core.py --check` exits 1 when the routing core
is stale.

**`a confirmed ModelingBrief is required before estimation; ...`** / **`the ModelingBrief has not been confirmed; ...`** / **`cannot confirm brief; missing: ...`**
Tier 4 estimators in `spa.analytics.causal` run only after a person confirms a Modeling
Brief. Draft it, show `brief.to_markdown()`, and call `brief.confirm(by="<name>")`.

## Tests, scan and plugin

**`plugin parity` failures in the test suite**
`plugin/` no longer matches its sources. Rebuild with
`.venv/bin/python scripts/build_plugin.py` and rerun `scripts/check_plugin_parity.py`.

**`make lint` fails on formatting**
Run `.venv/bin/python -m ruff format .` (ruff is pinned in the `dev` extra) and check the
diff.

**`spa scan` reports findings**
Each finding names the file, line and rule, with the match masked. Remove the secret or name.
For a false positive from a generic rule, add `scan:allow` to that line. Scanner errors:
`error: the denylist must live outside the repository` (move it to `~/.spa/denylist.txt` or
set `SPA_DENYLIST`), `error: denylist <path> not found`.

**Eval prompts fail after you change the generator**
Rerun `spa eval --mode gold`, read each failing check, and update the ranges in
`eval/golden.yaml` (see `eval/README.md`).
