# Onboarding guide

This guide takes you from a fresh clone to contributing knowledge, running evals and shipping
the plugin. It assumes you are comfortable with a terminal and git, and that you know (or
want to learn) the business the agent answers questions about. You do not need to know the
Python library.

The demo domain is **Acme Support**, a fictional help desk with three channels (phone, chat,
email), an in-house team and two outsourcing partners. Every example here runs against its
synthetic warehouse.

Contents:

1. [What the agent is and is not](#1-what-the-agent-is-and-is-not)
2. [Setup](#2-setup)
3. [Your first question](#3-your-first-question)
4. [How the knowledge graph is organised](#4-how-the-knowledge-graph-is-organised)
5. [Authoring each node type](#5-authoring-each-node-type)
6. [Staging and review](#6-staging-and-review)
7. [Validation](#7-validation)
8. [Evals](#8-evals)
9. [The plugin bundle](#9-the-plugin-bundle)
10. [Checklist before a pull request](#10-checklist-before-a-pull-request)

## 1. What the agent is and is not

**It is** an analyst that answers questions with numbers from read-only queries. It reads
the knowledge graph (KG) before writing SQL, uses the definitions it finds there, and has
its write-ups checked by a deterministic judge.

**It is not** a source of definitions. If the graph does not define a term, the agent should
say so and ask, not guess. That is why your nodes matter: each one removes a way for the
agent (or a new analyst) to get a number wrong.

Three rules hold everywhere:

- The knowledge graph defines; code enforces; the model plans and explains.
- Every number comes from a query result.
- The agent proposes knowledge; a person approves it.

## 2. Setup

### Prerequisites

- Python 3.13–3.15 (`python3.15 --version` by default; Python 3.13 and 3.14 are supported).
- `git` and `make`.
- Optional: Claude Code or Cursor, if you want to drive the agent rather than the CLI.

### Install

```bash
git clone <your-fork-url> service_performance_data_agent_public
cd service_performance_data_agent_public
python3.15 --version                # Confirm the current default interpreter.
make setup                          # Use Python 3.15; set PYTHON=python3.13 or python3.14 to select another.
make setup PYTHON=python3           # Use this alias only when it resolves to Python 3.13–3.15.
```

`scripts/setup.sh` is an alternative that also generates the demo data, validates the
graph, installs the git hooks, copies `.env.example` to `.env` and runs `spa doctor`:

```bash
scripts/setup.sh                    # core + dev tools
scripts/setup.sh --extras mcp,graph # plus optional extras
```

Optional dependency groups (`pyproject.toml`):

| Extra | Adds | Needed for |
|---|---|---|
| `stats` | scipy, statsmodels, scikit-learn | Exact test tails, ETS forecasts, double machine learning |
| `causal-ml` | econml | The econml backend for double machine learning |
| `voc` | sentence-transformers | Embedding or hybrid TF-IDF/embedding voice-of-customer search (TF-IDF needs nothing) |
| `mcp` | mcp | The MCP server |
| `graph` | networkx, neo4j | Graph export, the optional Neo4j backend |
| `integrations` | boto3, requests, opentelemetry-api | S3 archive, the GitHub crawler over HTTP, OpenTelemetry tracing |
| `google` | Google API client libraries | Google Drive and Docs delivery |

Install one with `.venv/bin/python -m pip install -e '.[stats]'`.

### Where things are written

Nothing generated goes into the repository. Everything lives under `$SPA_HOME` (default
`~/.spa`):

| Path | Holds |
|---|---|
| `$SPA_HOME/demo/acme.duckdb` | The demo warehouse (override with `$SPA_DEMO_DB`) |
| `$SPA_HOME/demo/ground_truth.json` | The answer key for the planted anomalies. Agents must never read it |
| `$SPA_HOME/cache/` | Query and schema cache (`spa cache clear` empties it) |
| `$SPA_HOME/output/` | Reports, eval scorecards |
| `$SPA_HOME/scratch/<session>/` | Per-session scratch, created by the session-start hook |

To experiment without touching your real home, point it at a temporary directory:

```bash
export SPA_HOME=$(mktemp -d)
```

Other variables are listed in `.env.example`: `SPA_KG_ROOT` (read a different graph),
`SPA_BACKEND` and `SPA_WAREHOUSE_CONFIG` (warehouse selection), `SPA_DENYLIST` (private scan
terms), `SPA_TRACE=1` (JSONL traces of every query).

### Generate the data and check the setup

```bash
.venv/bin/spa data generate
.venv/bin/spa doctor
```

`spa data generate` prints the row counts (8,000 customers, 120 agents, 77,676 contacts,
13,849 surveys with the default seed 7). `spa doctor` prints one line per check with `OK`,
`WARN` or `FAIL`, and a `fix:` line for each problem. Warnings about optional extras, staged
drafts or git hooks are fine on a first run.

The commands below use `spa` for `.venv/bin/spa`. Run `source .venv/bin/activate` to get the
short form.

## 3. Your first question

### From the command line

Take the question *"What was FCR for partner_b in August 2025?"*.

**Resolve it first.** This is the gate every data question passes before any SQL:

```bash
spa kg resolve "FCR for partner_b in August 2025"
```

The output is a markdown resolution artifact: tier 2, metric `fcr_rate`, filter
`vendor=partner_b`, window 2025-08-01 to 2025-08-31, tables `contacts` and `agents`, the join
key, the mandatory filter `c.is_test = FALSE`, and three prior findings about `partner_b`.
Add `--out FILE` to save it (agents write it to the session scratch as `kg_resolution.md`),
or `--json` for the structured form.

**Compute the metric from its definition:**

```bash
spa metric fcr_rate --start 2025-08-01 --end 2025-08-31 --filter vendor=partner_b
spa metric fcr_rate --start 2025-08-04 --end 2025-08-17 --by vendor --show-sql
```

`--show-sql` prints the SQL the builder generated from the nodes (to stderr), including the
join and the mandatory filter. `--grain day|week|month|quarter|year` adds a period column;
`--segment <id>` applies a segment.

**Write your own SQL** and watch the contract work:

```bash
spa sql "SELECT COUNT(*) FROM contacts c"
# error: Missing mandatory filter on contacts: add `c.is_test = FALSE` as a top-level AND condition ...

spa sql "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE AND c.channel = 'Chat'"
# WARNING: 'Chat' is not a known value of channel. Did you mean 'chat'?
```

**Ask why it moved** (tier 3):

```bash
spa rca fcr_rate --baseline 2025-07-21:2025-08-03 --current 2025-08-04:2025-08-17 \
    --out "$SPA_HOME/output/fcr.md"
spa judge "$SPA_HOME/output/fcr.md"
```

The report opens with the headline `fcr_rate went down from 71.1% to 66.8%`, shows a
significant two-proportion z-test (p = 0.0005), ranks six dimensions, and localises the drop
to `vendor x channel = partner_b | chat` (85% of the change). `--out` also writes
`fcr.evidence.json`, which the judge uses to check every number. Edit a number in the report
and run the judge again: it fails, and says which check broke.

### With an agent

Open the repository in Claude Code or Cursor and ask the same question in plain words. The
agent reads `AGENTS.md`, runs the `kg-resolver` skill, then the `metrics` or `rca` skill,
and runs `spa judge` before showing a written deliverable. In Claude Code, `/spa <question>`
is an explicit entry point and `/spa-doctor` runs the environment check.

Try a question the graph cannot answer, such as *"how is our revenue doing"*: the resolver
returns "Which metric? None of the words matched a metric node." and the agent should ask
rather than invent a revenue metric.

## 4. How the knowledge graph is organised

Each node is one markdown file: YAML frontmatter between `---` lines, then a body.

### Type comes from the directory

The type is the first directory in the path that is a typed directory
(`src/spa/kg/taxonomy.py`). The facet roots `core/`, `methodology/`, `context/`, `log/` and
`domains/` only group folders. So `core/metrics/fcr_rate.md` and
`domains/billing/metrics/refund_rate.md` are both `metric` nodes. Files and folders that
start with `_` (`_templates/`, `_staged/`, `_template.md`) are never nodes.

| Directory | Type |
|---|---|
| `metrics/` | `metric` |
| `tables/` | `table` |
| `segments/` | `segment` |
| `dimensions/` | `dimension` |
| `dimension-values/` | `dimension-value` |
| `sql-patterns/` | `sql-pattern` |
| `lexicon/` | `lexicon` |
| `entities/` | `entity` |
| `vendors/` | `vendor` |
| `business-context/` | `business-context` |
| `analysis-patterns/` | `analysis-pattern` |
| `analytical/` | `analytical` |
| `data-incidents/` | `data-incident` |
| `findings/` | `finding` |
| `reference/` | `reference` |

### Fields every node has

| Field | Rule |
|---|---|
| `id` | Lowercase letters, digits, `_` and `-`. Equals the filename without `.md`. Findings and data incidents may add a date prefix to the filename (`2025-08-25-partner-b-chat-fcr-drop.md` has id `partner-b-chat-fcr-drop`). Unique across the graph. |
| `title` | Human readable. |
| `type` | Must match the directory. |
| `last_verified` | `YYYY-MM-DD`: the last date someone checked the node was true. |
| `related` | A list of bare node ids (`[contacts, fcr_rate]`), never paths or links. May be `[]`. |

The per-type required fields and enums are in `knowledge_graph/SCHEMA.md`. When that page and
the code disagree, the code wins.

### Where to start reading

`knowledge_graph/README.md` maps the facets; `INDEX.md` lists every node by type;
`TARGETS.md` holds monthly targets and intention-to-target bands; `SOURCES.md` records where
facts came from.

## 5. Authoring each node type

Start from a template. `knowledge_graph/_templates/` has one for metric, table, segment,
dimension, sql-pattern, lexicon, finding and data-incident, and every node folder has its own
`_template.md`.

The examples below add a hypothetical **callbacks** table to Acme (callbacks promised to
customers whose contact was not resolved). Each one passes `spa kg validate --strict`. The
`callbacks` table does not exist in the demo warehouse, so queries against it fail until a
real table backs it; the `chat_share` metric and `tier2_agents` segment examples run as-is.

### Metric (`core/metrics/`)

The frontmatter is executable: the builder turns it into SQL, and the judge enforces
`valid_range`.

```yaml
---
id: chat_share
title: Chat share of contacts
type: metric
last_verified: 2026-11-25
related: [contacts, channel, channel-chat]
aliases: [chat share, share of chat, chat mix]
table: contacts                  # id of the table node
numerator: SUM(CASE WHEN c.channel = 'chat' THEN 1 ELSE 0 END)
denominator: COUNT(*)            # omit for counts
volume: COUNT(*)
unit: rate                       # count | rate | minutes | score | dollars
direction: neutral               # higher_better | lower_better | neutral
valid_range: [0, 1]              # impossible outside this: the judge fails the report
typical_range: [0.3, 0.5]        # normal; outside it is surprising, not wrong
min_volume: 30                   # below this, report "insufficient volume"
date_column: c.contact_date
---

## Definition

Share of non-test contacts opened on the chat channel.

## Caveats

- `channel` literals are lowercase; `'Chat'` matches nothing.
```

Required: `table`, `numerator`, `unit`, `direction`, `valid_range`, `date_column`. Body
headings `## Definition` and `## Caveats`. Expressions use the table's alias (`c.`). Check it:

```bash
spa metric chat_share --start 2025-01-01 --end 2025-12-31 --grain quarter --show-sql
spa kg resolve "chat share by quarter in 2025"
```

### Table (`core/tables/`)

The most important node type: its `mandatory_filters` and `known_literals` are enforced on
every query.

```yaml
---
id: callbacks
title: Callbacks (one row per scheduled callback)
type: table
last_verified: 2026-11-25
related: [contacts]
full_name: callbacks             # what goes in FROM (schema.table on a real warehouse)
alias: cb                        # the alias every metric, segment and pattern uses
grain: one row per callback_id
date_column: scheduled_date
refresh: daily
columns:
  callback_id: Primary key.
  contact_id: Foreign key to contacts (the contact that asked for a callback).
  scheduled_date: Date the callback was due (DATE).
  outcome: completed, no_answer or cancelled (lowercase).
  is_test: TRUE for QA traffic. Always exclude.
mandatory_filters:
  - column: is_test
    sql: cb.is_test = FALSE
    reason: QA callbacks are always marked completed and inflate the completion rate.
known_literals:
  outcome: [completed, no_answer, cancelled]
joins:
  - table: contacts
    condition: cb.contact_id = c.contact_id   # `condition`, never `on`
---

## Purpose

Callbacks promised to customers whose contact could not be resolved in one go.

## Caveats

- A contact can have several callbacks; count contacts with `COUNT(DISTINCT cb.contact_id)`.
```

For a table that already exists in the warehouse, let the tool draft it:
`spa kg draft-table <schema.table> [--domain NAME]` stages a node with the live columns and
`TODO` placeholders for everything the warehouse cannot tell you (see section 6).

For a Unity Catalog table, use the local metadata API:

```bash
spa kg draft-unity-catalog-table <catalog.schema.table> [--domain NAME]
```

The command sends one read-only `GET` request to `http://127.0.0.1:8080/api/2.1/unity-catalog`
and reads table and column metadata only. It does not read table rows or run SQL. Use
`--base-url` to set another loopback API base URL. The URL can be the server origin or the
exact Unity Catalog API path. Redirects are always blocked. For a remote HTTPS endpoint, add
`--allow-remote` so the network transfer is explicit. The command stages a draft under
`knowledge_graph/_staged/`. Review and approve it with `spa kg review` before the draft can
change the active graph. The imported metadata does not define metric meaning, business rules,
or data quality checks. Add and verify those details during review.

### Segment (`core/segments/`)

A named population expressed as one filter on one table.

```yaml
---
id: tier2_agents
title: Tier 2 agents
type: segment
last_verified: 2026-11-25
related: [agents, team]
aliases: [tier 2, second line, escalation team]
table: agents
filter: a.team = 'tier2'
---

## Definition

Contacts handled by agents on the tier 2 (escalation) team.
```

Check it: `spa metric fcr_rate --start 2025-08-04 --end 2025-08-17 --segment tier2_agents`.

### Dimension (`core/dimensions/`)

A column to break a metric down by. Every dimension node is a group-by candidate for the
builder and for `spa rca`, so adding one changes what RCA explores.

```yaml
---
id: callback_outcome
title: Callback outcome
type: dimension
last_verified: 2026-11-25
related: [callbacks]
table: callbacks
column: cb.outcome
values: [completed, no_answer, cancelled]
---

## Definition

Breakdown by `cb.outcome`. Values: completed, no_answer, cancelled.
```

`values` is also the list `spa metric --filter callback_outcome=<value>` accepts.

### Dimension value (`dimension-values/<group>/`)

One node per value, for the profile and quirks of a single slice. These are never group-by
columns, which is why they live apart from `dimensions/`.

```yaml
---
id: callback-no-answer
title: No answer
type: dimension-value
last_verified: 2026-11-25
related: [callback_outcome, callbacks]
group: callback-outcomes
available: true                  # false when the warehouse cannot identify this value
dimension: callback_outcome
table: callbacks
predicate: cb.outcome = 'no_answer'
---

## Profile

The agent called on the scheduled date and nobody picked up.
```

### SQL pattern (`core/sql-patterns/`)

A vetted query to adapt. Every `sql` block is checked by the guard and the contract during
validation, so a pattern that forgets a mandatory filter fails `spa kg validate` locally.

````markdown
---
id: callback_completion_weekly
title: Weekly callback completion rate
type: sql-pattern
last_verified: 2026-11-25
related: [callbacks, callback_completion_rate]
queries_tables: [callbacks]
computes_metrics: [callback_completion_rate]
---

## When to use

"How has callback completion trended?" at weekly grain.

## SQL

```sql
SELECT
  DATE_TRUNC('week', cb.scheduled_date) AS week,
  SUM(CASE WHEN cb.outcome = 'completed' THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS callback_completion_rate,
  COUNT(*) AS volume
FROM callbacks cb
WHERE cb.is_test = FALSE
  AND cb.scheduled_date BETWEEN DATE '2025-07-01' AND DATE '2025-09-30'
GROUP BY 1
ORDER BY 1
```
````

(This pattern assumes a `callback_completion_rate` metric node on `callbacks`, written the
same way as `chat_share`.)

### Lexicon (`core/lexicon/`)

Maps the words people use to a node id, or to `unavailable` when the warehouse cannot answer.

```yaml
---
id: ring_back
title: Ring-back (a callback)
type: lexicon
last_verified: 2026-11-25
related: [callbacks, callback_completion_rate]
term: ring-back
means: callback_completion_rate   # a node id, or "unavailable"
aliases: [ring-back, ring back, ringback rate]
---

## Meaning

Team-lead slang for a callback. "Ring-back rate" means `callback_completion_rate`.
```

With that node live, `spa kg resolve "what is the ring-back rate?"` resolves to
`callback_completion_rate`. Use `means: unavailable` for things like a survey question that is
never asked; the resolver then flags the term instead of approximating it. Acronyms that mean
different things to different teams go in `core/lexicon/acronym-collisions.md`.

### Entity (`core/entities/`)

A business object that metrics attach to, with its key.

```yaml
---
id: callback
title: Callback (a promised follow-up call)
type: entity
last_verified: 2026-11-25
related: [callbacks, contact]
primary_table: callbacks
key: callback_id
---

## Definition

A follow-up call an agent promised to a customer whose contact was not resolved.

## Identifiers

- `callbacks.callback_id`: primary key.
- `callbacks.contact_id`: the contact that asked for it.
```

### Vendor (`context/vendors/`)

One node per staffing vendor. `vendor_literal` is the exact value in `agents.vendor`.

```yaml
---
id: vendor-partner-c
title: partner_c (hypothetical third outsourcing partner)
type: vendor
last_verified: 2026-11-25
related: [vendor, vendor-model]
vendor_literal: partner_c
---

## Profile

Who they are, how many agents, which queues.

## Key quirks

- Anything that makes their numbers look different for reasons other than performance.
```

### Business context (`context/business-context/`)

How the organisation works and why the data looks the way it does. No required fields beyond
the universal ones.

```yaml
---
id: callback-policy
title: When agents offer a callback
type: business-context
last_verified: 2026-11-25
related: [callbacks]
---

## Context

Agents offer a callback when a contact needs work they cannot finish in one session.
```

### Analytical rule (`methodology/analytical/`)

A rule every analysis follows: significance thresholds, output format, volume floors.

```yaml
---
id: callback-volume-floor
title: Report callback metrics weekly, not daily
type: analytical
last_verified: 2026-11-25
related: [callback_completion_rate, significance-policy]
---

## Rules

- Daily callback volume is too small to read; report weekly or monthly.
```

The `output-format-spec` node in this folder defines the report sections the judge checks;
change it together with `src/spa/judge.py`.

### Analysis pattern (`methodology/analysis-patterns/`)

A step-by-step playbook for a recurring analysis. `analyzes` lists metric ids.

```yaml
---
id: callback-review
title: Reviewing callback completion
type: analysis-pattern
last_verified: 2026-11-25
related: [callback_completion_rate, callback-volume-floor]
analyzes: [callback_completion_rate]
---

## When to use

Someone asks whether callbacks are being kept.

## Steps

1. Check `log/data-incidents/` for the window.
2. Pull `callback_completion_weekly`; break down by `callback_outcome`.
```

### Data incident (`log/data-incidents/`)

A dated data problem. The resolver attaches it to every question whose window overlaps
`start`..`end`, and `spa rca` lists it under Caveats.

```yaml
---
id: callback-outcome-blank-2025-09
title: Callback outcomes blank, 2025-09-01 to 2025-09-02
type: data-incident
last_verified: 2026-11-25
related: [callbacks, callback_completion_rate]
affects_metrics: [callback_completion_rate]
start: 2025-09-01
end: 2025-09-02
status: resolved                 # open | resolved | monitoring
---

## Impact

Outcomes were not written for two days, so completion reads low for that week.

## Workaround

Exclude 2025-09-01 to 2025-09-02 from weekly trends, or caveat the week.
```

### Finding (`log/findings/`)

What a past analysis concluded, so the next one starts there. Name the file with the date
prefix: `log/findings/2025-09-15-callback-completion-dip.md`.

```yaml
---
id: callback-completion-dip
title: Callback completion dipped in early September 2025 because of missing outcomes
type: finding
last_verified: 2026-11-25
related: [callback_completion_rate, callback-outcome-blank-2025-09]
finding_type: data-quality       # rca | trend | anomaly | experiment | data-quality
date: 2025-09-15
status: active                   # active | superseded | stale
metrics: [callback_completion_rate]
direction: down
---

## Summary

The week of 2025-09-01 looked about ten points worse. It was the blank-outcome incident, not
a real change.

## Evidence

- `callback_completion_weekly` for 2025-08-01 to 2025-09-30, with and without the two days.
```

When a later analysis replaces a finding, set `status: superseded` rather than deleting it.
`scripts/mark_stale_findings.py` (dry run unless `--apply`) marks old findings `stale`.

### Reference (`reference/`)

Taxonomies and friction points. `reference_kind` is `taxonomy` or `friction-point`.

```yaml
---
id: friction-missed-callback
title: "Nobody called me back"
type: reference
last_verified: 2026-11-25
related: [callback_completion_rate, callbacks]
reference_kind: friction-point
---

## Purpose

Customers who were promised a callback and did not get one contact again, angrier.
```

### Domains (`domains/<name>/`)

A subject area with its own folder. `spa new-domain <name>` creates `metrics/`, `tables/`,
`segments/`, `dimensions/`, `sql-patterns/`, `lexicon/` and a `README.md`. Validation and
resolution treat `domains/` exactly like `core/`; the folder only groups the nodes for people.
Domain names are lowercase letters, digits and hyphens.

## 6. Staging and review

People with commit access can edit nodes directly and open a pull request. Agents, and
anyone proposing a change for someone else to check, stage a draft instead.

A draft is the complete proposed node plus one `staging:` block, saved under
`knowledge_graph/_staged/<folder>/<id>.md`, where `<folder>` is the target directory name:

```yaml
---
id: ring_back
title: Ring-back (a callback)
type: lexicon
last_verified: 2026-11-25
related: [callbacks, callback_completion_rate]
term: ring-back
means: callback_completion_rate
aliases: [ring-back, ring back, ringback rate]
staging:
  change_type: new               # new | update | deprecate
  target_node: core/lexicon/ring_back.md   # relative to knowledge_graph/
  evidence: Team leads used "ring-back rate" in three requests this week.
  proposed: 2026-11-25
---

## Meaning

Team-lead slang for a callback. "Ring-back rate" means `callback_completion_rate`.
```

Ways to create one:

- Write the file by hand, as above.
- Ask the agent: the `contribute` skill (or `/spa-contribute <what to learn>` in Claude Code)
  writes the draft.
- From Python: `spa.kg.review.stage(meta, body, target_node, change_type, evidence)`.
- Over MCP: the `kg_stage_draft` tool.
- From the warehouse: `spa kg draft-table <table>`, or the crawler
  (`python scripts/crawl_github.py crawl <owner/repo or local path>`).

Then review:

```bash
spa kg review                                   # list drafts, each with "valid" or its problems
spa kg review --diff ring_back                  # unified diff against the live node
spa kg review --impact ring_back                # read-only declared dependency report
spa kg review --approve ring_back               # validate, write the node, regenerate INDEX.md
spa kg review --reject ces --note "Not measured; keep out until the survey asks it"
spa kg review reindex                           # regenerate KG_PENDING_COMMITS.md
```

The impact report includes a `body_changed` flag for staged updates. It is `null` for new nodes.
This flags explanatory text edits. It does not assess their meaning or data impact.

The positional forms (`spa kg review approve ring_back`) work too. What each step does:

- **Approve** validates the draft against its target type, refuses while any `TODO`
  placeholder remains, strips the `staging:` block, writes the node to `target_node`, removes
  the draft, regenerates `INDEX.md` and `KG_PENDING_COMMITS.md`. Commit the node and both
  files.
- **Impact** lists dependents reached through declared graph references. It also lists exact
  evaluation identifier mentions as uncertain evidence. It does not execute SQL or models,
  inspect consumers outside the graph, or predict numeric result changes.
- **Reject** moves the draft to `_staged/_rejected/` with the date and note. Earlier
  rejections with the same name are kept.
- **`change_type`** `new` refuses an existing target or id; `update` and `deprecate` need the
  target to exist. Approving a `deprecate` sets `deprecated: true` on the node (findings get
  `status: superseded`).

Agents never edit live nodes during an analysis: the resolution they are working from must
stay stable.

## 7. Validation

```bash
spa kg validate --files knowledge_graph/core/metrics/chat_share.md   # just your file
spa kg validate --strict                                              # validate the whole graph
spa kg index                                                          # regenerate INDEX.md
```

- Without `--strict`, missing body headings are warnings. With `--strict`, warnings fail too.
- Nodes whose `last_verified` is more than 180 days old are reported as `STALE`, but only
  fail with `--fail-stale`. Run that on a schedule, not in `make check`, so a calendar date
  never breaks a build.
- A full-graph run also fails when `INDEX.md` is out of date.
- SQL patterns are checked by the guard and the query contract, not executed.

Examples of real messages (the full list is in [KG_AUTHORING.md](KG_AUTHORING.md) and
[TROUBLESHOOTING.md](TROUBLESHOOTING.md)):

```text
ERROR   .../core/metrics/bad_metric.md: type `segment` does not match directory type `metric`
ERROR   .../core/metrics/bad_metric.md: `related` references unknown node `nope_node`
ERROR   .../core/tables/badtable.md: each join needs `table` and `condition` (not `on`: YAML reads it as true)
WARNING .../core/tables/badtable.md: missing heading `## Caveats`
ERROR   knowledge_graph/INDEX.md is out of date: run `spa kg index`
```

Other checks worth knowing:

- `spa kg drift` compares every table node's columns with the live warehouse.
- `scripts/audit_kg_frontmatter.py` reports structural frontmatter defects;
  `scripts/fix_kg_frontmatter.py` fixes the mechanical ones.
- `scripts/check_freshness.py` reports stale tables, unverified nodes and a stale Neo4j cache.
- `scripts/enrich_kg_nodes.py` compares table nodes with the warehouse and can stage drafts
  for undocumented columns (`--stage`).

## 8. Evals

Two suites, both offline:

```bash
spa eval --mode gold        # eval/golden.yaml through eval/run_eval.py
spa eval-agent              # eval/resolver_golden.yaml: resolver, SQL result match, RCA
```

- **`spa eval`** runs every gold query and its checks, confirms each trap query (missing
  filter, wrong-case literal, fan-out join) is caught, and confirms each RCA prompt's
  `ground_truth_id` exists. `--mode answers --answers FILE.jsonl` scores an agent's recorded
  SQL and answers instead. Scorecards go to `$SPA_HOME/output/eval/`. Options: `--ids`,
  `--golden`, `--out`, `--rel-tol`, `--executor`.
- **`spa eval-agent`** calls an agent function `answer(question: str, graph: Graph) -> str |
  None` (SQL, or `None` to abstain) on each question, checks the resolution against `expect`,
  matches the SQL's result against `gold_sql`, and runs RCA items against the planted
  anomalies. The default agent, `spa.evals.baseline:answer`, is the resolver plus the builder
  with no model: the floor an LLM agent should beat. Use `--agent my_pkg.agent:answer`,
  `--suites resolver,sql,rca` and `--fail-under 0.9`.

Add a question when you add knowledge:

```yaml
# eval/resolver_golden.yaml, under questions:
  - id: chat_share_quarterly
    question: What was chat share by quarter in 2025?
    expect: {tier: 2, metrics: [chat_share], grain: quarter}
```

Run the suite, read the failure, and adjust either the question's `expect` or the node's
`aliases`. `eval/README.md` documents the golden prompt schema, check types and trap
categories. The golden set is a regression floor, not a benchmark: extend it with questions
your users actually ask.

## 9. The plugin bundle

`plugin/` is the distributable Claude Code plugin. It is generated, never hand-edited.

```bash
.venv/bin/python scripts/build_plugin.py                 # rebuild plugin/
.venv/bin/python scripts/build_plugin.py --out /tmp/b    # build somewhere else
.venv/bin/python scripts/check_plugin_parity.py          # fail on drift; part of the test suite
.venv/bin/python scripts/build_routing_core.py --check   # hooks/routing-core.md matches AGENTS.md
```

The build copies `skills/`, `agents/`, `commands/`, `hooks/`, the whole `knowledge_graph/`,
`src/spa/` (as `lib/spa/`), `eval/` and `config/`, generates `hooks/routing-core.md` from
`AGENTS.md`, adds the launchers `scripts/spa-python` and `scripts/spa`, and writes
`MANIFEST.json` with the SHA-256 of every file. The build is deterministic, so the parity
check rebuilds into a temporary directory and compares hashes. Rebuild after any change to
those sources, or the tests fail.

On first use the launcher creates a virtual environment in `$SPA_HOME/venv` and installs the
core dependencies; `SPA_EXTRAS=stats,mcp` adds groups, `SPA_PYTHON` uses a given interpreter
instead, and `SPA_KG_ROOT` points it at a different graph. Try it:

```bash
plugin/scripts/spa kg validate
```

To install it in Claude Code, add the repository as a marketplace and install the plugin
(`PLUGINS.md` has the commands).

## 10. Checklist before a pull request

- [ ] `spa kg validate --strict` passes and `spa kg index` has been run.
- [ ] `spa kg resolve` gives the answer you meant for a real question that uses your node.
- [ ] For a metric, `spa metric <id> ... --show-sql` runs and the number looks right.
- [ ] A golden question covers anything new the resolver must understand.
- [ ] The plugin is rebuilt if you changed anything it bundles.
- [ ] `make check` passes and `spa scan` reports 0 findings.
- [ ] `CHANGELOG.md` has a line under "Unreleased".

See [STYLE_GUIDE.md](../STYLE_GUIDE.md) for how to write nodes, prose and code.
