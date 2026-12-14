# Building a new solution on the template

The demo domain (Acme Support) shows every moving part. This guide replaces it, or adds to
it, with your own data. Keep `make check` green after each step.

## 1. Fork and rename

1. Copy the repo, set your own git identity (`git config user.name`, `git config user.email`),
   and update `pyproject.toml` (`name`, `description`) and `LICENSE`.
2. Create your private denylist at `~/.spa/denylist.txt` (or point `$SPA_DENYLIST` at it):
   one term per line for anything that must never be published (company and product names,
   internal hostnames, colleagues). It stays outside the repo; `spa scan` reads it.

## 2. Connect a warehouse

1. Pick a backend in `config/warehouse.yaml` (or set `SPA_BACKEND`). Fill its settings with
   `${ENV}` placeholders, never literal values.
2. Write a backend: any object with `name`, `dialect` and `query(sql) -> pandas.DataFrame`,
   built from the settings in `config/warehouse.yaml`. Register it under the name you use in
   that file:

   ```python
   # my_pkg/warehouse.py
   from spa.sql.backends import register_backend

   class SnowflakeBackend:
       name, dialect = "snowflake", "snowflake"   # dialect: the sqlglot dialect name

       def __init__(self, settings: dict):
           self.settings = settings               # already expanded from ${ENV} placeholders

       def query(self, sql: str):
           ...                                    # connect with a SELECT-only role, return a DataFrame

   register_backend("snowflake", SnowflakeBackend)
   ```

   `spa kg validate` reads this class-level `dialect` without constructing the backend or
   connecting to the warehouse. If a factory cannot expose a class-level dialect, set
   `snowflake.dialect` in `config/warehouse.yaml`.

   The registration happens on import. Import the module from your agent's entry point,
   and for the command line use a two-line wrapper that imports it and then calls
   `spa.cli.main()` (shown in [SETUP_WAREHOUSE.md](SETUP_WAREHOUSE.md)). The alternative is
   to replace the matching `StubBackend` entry in `src/spa/sql/backends.py` directly. Only
   execution goes in the backend: the guard and the contract already run before it. Set a
   statement timeout on the warehouse side too.
3. Check: `spa sql --sql "SELECT 1 AS ok"` through your entry point. The tests always run on
   the bundled DuckDB demo, whatever `config/warehouse.yaml` says, so `make check` stays
   green.

[SETUP_WAREHOUSE.md](SETUP_WAREHOUSE.md) covers the interface, configuration and the
differences a real warehouse brings (identifier case, function denylist, dialects).

## 3. Document your tables

For each table people query:

```bash
spa kg draft-table analytics.orders --domain commerce   # stages a node from the live schema
# edit knowledge_graph/_staged/tables/orders.md: replace every TODO
spa kg review --diff orders                             # compare with what is live
spa kg review --approve orders                          # refuses while TODOs remain; updates INDEX.md
```

Fill in what the warehouse cannot tell you: the **grain** (one row per what?), the
**mandatory filters** (test traffic, soft deletes, the current-version flag), the
**known literals** for coded columns, the **joins**, and the caveats that have burned
someone before. `spa kg drift` later tells you when the warehouse and the node disagree.

Use `spa new-domain <name>` to give a new subject area its own folder under
`knowledge_graph/domains/`. Validation and resolution treat it exactly like `core/`.

## 4. Define metrics, segments and dimensions

Copy `knowledge_graph/_templates/metric.md` for each metric ([ONBOARDING.md](ONBOARDING.md)
has a validated example of every node type). The fields are executable:

- `numerator` / `denominator` are SQL expressions over the table's alias.
- `valid_range` is what is *impossible* (the judge fails reports outside it);
  `typical_range` is what is *normal*.
- `aliases` are the words people actually use. This is most of the resolver's accuracy.

Then segments (a filter on one table) and dimensions (a column to break down by, with its
values). Check each with:

```bash
spa metric <id> --start 2025-01-01 --end 2025-01-31 --show-sql
spa kg resolve "the question someone actually asked"
```

Business jargon that maps to an existing node, or to something the warehouse cannot answer,
goes in `lexicon/` (`means: <node id>` or `means: unavailable`).

## 5. Write the knowledge people forget

The nodes that make the agent better than a fresh analyst are not metrics:

- **Data incidents** (`log/data-incidents/`): dated outages, gaps and backfills. The resolver
  attaches them to every question whose window overlaps.
- **Findings** (`log/findings/`): what a past analysis concluded, so the next one starts there.
- **Analysis patterns** and **analytical** rules (`methodology/`): how your team decides a
  move is real, and what a deliverable must contain.
- **SQL patterns** (`sql-patterns/`): queries that took effort to get right. Each one is
  validated against the contract by `make check` before you open a pull request.

## 6. Add golden questions

Add the questions your stakeholders ask, with the expected resolution and a hand-written gold
query, to `eval/resolver_golden.yaml`; add value checks and trap queries to
`eval/golden.yaml` (see `eval/README.md`). Then:

```bash
spa eval                                    # gold SQL, value ranges, traps
spa eval-agent --agent my_pkg.agent:answer  # your agent: resolver, SQL match, RCA
```

An agent is any function `answer(question: str, graph: Graph) -> str | None` that returns SQL
(or `None` to abstain). The baseline, `spa.evals.baseline:answer`, needs no model; beat it.

## 7. Adapt the agent layer

- Edit `AGENTS.md` for your tiers, policies and output format, and keep the skills'
  commands in sync with it.
- Add a skill under `skills/<name>/SKILL.md` for each new capability. Skills call `spa`
  commands; they never connect to the warehouse directly.
- Keep the hooks: the mutating-SQL hook is the second line of defence.
- If you ship the Claude Code plugin, update `.claude-plugin/plugin.json` and
  `marketplace.json` with your names, and rebuild with `python scripts/build_plugin.py`
  after every change to the skills, commands, hooks, graph or library. The test suite fails
  while `plugin/` is out of date.

## 8. Keep it fresh

`spa kg validate --fail-stale` fails on nodes not verified for 180 days. Run it on a
schedule (it is not part of `make check`, so a calendar date never breaks a build) and
re-verify or retire what it lists.

## 9. Before publishing anything

```bash
make check        # lint, tests, KG validation, scan, eval
spa scan          # zero findings, with your private denylist present
git log --format='%an <%ae>' | sort -u   # the identity you intend to publish
```
