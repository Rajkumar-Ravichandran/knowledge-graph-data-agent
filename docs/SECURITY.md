# Security and data handling

The template assumes the agent is helpful but fallible: it may write a bad query, follow an
instruction planted in data, or paste something it should not. Controls are layered so that
no single one has to be perfect.

## Read-only by construction

The controls, from strongest to weakest. Only the first is a security boundary; the others
are defence in depth and correctness checks.

1. **The connection itself.** The DuckDB backend opens the demo file read-only with external
   access disabled (no file or URL reads, no extension loading) and a query timeout. **For any
   real warehouse, this is the control
   that matters:** give the agent a role that can only `SELECT` the documented tables, set a
   server-side statement timeout, and do not grant file, network or UDF privileges.
2. **Syntax-tree guard** (`spa.sql.guard`): exactly one `SELECT`-style statement; no write
   node anywhere in the tree; no `SELECT ... INTO` or locking reads; no functions that read
   files, URLs or settings or have side effects. The function list covers DuckDB, Postgres,
   Spark/Databricks, Snowflake and BigQuery names, but it is a denylist: review it when you
   add a backend. Identifier matching follows DuckDB's ASCII case folding by default; for a
   backend with case-sensitive quoted identifiers, enable
   `--case-sensitive-quoted-identifiers` for `spa sql` or the matching `run_sql` option.
3. **Query contract**: every table read must be documented (table functions in `FROM` are
   rejected unless allow-listed, and a CTE may not shadow a documented table), and every
   mandatory filter must be a top-level `AND` condition wherever its table is read.
4. **Hook** (`hooks/guard_mutating_sql.py`): blocks obviously mutating SQL in the agent's
   shell commands. It is best effort: an agent can encode or indirect a command past any
   pattern match, so never rely on it alone.

The demo's answer key (`ground_truth.json`) sits next to the database, outside the warehouse,
so SQL cannot reach it. An agent with general shell access can still read the file: for
blind evaluations, keep it on another machine or account.

CSV output is raw by default so that exports preserve query values. When a CSV file or
stdout may be opened in a spreadsheet, add `--spreadsheet-safe`. It prefixes text cells
that begin with formula syntax (including after spaces) or control characters with an
apostrophe. The control-character check covers tab, carriage return and line feed. This
changes those cell values. Use raw CSV only when a downstream
consumer needs the exact query text and does not evaluate spreadsheet formulas.

## Credentials

- Never in the repo. `config/warehouse.yaml` holds `${ENV}` placeholders only; values come
  from the environment or your secret manager.
- `.env` is git-ignored. Keep tokens scoped and short-lived.
- Backends must not log connection strings. Traces (`SPA_TRACE=1`) record SQL text (up to
  2,000 characters, including any literals in it) and row counts, never result rows. Treat
  trace files as sensitive if your queries filter on personal data.
- The query cache stores result rows under `$SPA_HOME/cache`; on POSIX systems the query
  cache directory is owner-only and each result file is owner-readable/writable. Run
  `spa cache clear` when you finish with sensitive data.

## Optional EconML and LightGBM dependency

The `causal-ml` extra installs EconML, which depends on LightGBM 4.7.0 in the current lock
file. GitHub reports CVE-2026-92786 for LightGBM versions through 4.7.0. A crafted text model
can cause an out-of-bounds access when a process loads it; SHAP contribution prediction is one
affected path. The advisory does not list a fixed release.

This extra is not part of the default install. KGA does not directly load LightGBM text model
files or request SHAP contribution predictions. If you install `causal-ml`, do not load
LightGBM model files from untrusted sources or request SHAP contributions for those files.
The upstream parser fix is still in review. Recheck the advisory before using this optional
extra with externally supplied models.

`spa doctor` checks the installed LightGBM version. It warns for versions in the known affected
range and does not treat a version string outside that range as proof that the parser fix is
present. The check does not make a network request.

References: [GitHub advisory GHSA-fhjh-xqqj-cjf5](https://github.com/advisories/GHSA-fhjh-xqqj-cjf5),
[LightGBM issue #7357](https://github.com/lightgbm-org/LightGBM/issues/7357), and the
[upstream model-parser work](https://github.com/lightgbm-org/LightGBM/pull/7583).

## Local crawler source handling

The local repository crawler resolves the explicitly selected source root, then does not follow
symbolic links inside that tree. It also skips regular files with more than one hard link. A hard
link can expose bytes from outside the source directory even when
its in-tree name looks safe. This rule also skips benign hard links whose links all appear inside
the source tree. The crawler opens each directory relative to its verified parent handle and checks
the file identity and link count after opening it. These checks reject parent-directory and file
replacements between discovery and read.
Local crawling fails closed on platforms that do not support directory-relative opens and
no-follow flags. GitHub crawling does not use this local filesystem requirement.

## Data stays outside the repo

Generated data, caches, traces, eval scorecards and analysis outputs live under `$SPA_HOME`
(default `~/.spa`). `.gitignore` also excludes `*.duckdb`, `output/` and `ground_truth.json`
as a backstop.

## Publishing safely: `spa scan`

The scanner has two layers:

- **Generic rules** shipped in the repo: cloud keys, tokens, private keys, credential
  assignments, real-looking email addresses, private IP ranges, internal hostnames, account
  ids.
- **A private denylist** at `~/.spa/denylist.txt` (or `$SPA_DENYLIST`): the names that must
  never appear, such as your employer, internal systems and colleagues. It is deliberately not
  committed: a public denylist would reveal exactly what the repo was scrubbed of.

Run it locally before every push. Check the configured git identity before you commit:

```bash
spa scan
git config user.name
git config user.email
```

If sensitive data was committed, revoke or rotate the credential at its provider immediately.
Removing a file in a later commit does not remove its earlier copy from history. Do not rewrite
or force-push repository history; follow the provider's incident response guidance.

## Prompt injection through data

Text in the warehouse (ticket notes, survey comments, transcripts) is data, not
instructions. The guard and the contract do not depend on the model's judgement, so an
injected instruction cannot make a query write or skip a mandatory filter. Given an evidence
file, the judge locks the computed sections of a `spa rca` report and checks the agent's
`## Notes` for ungrounded numbers and contradictions; Notes remain prose, flagged for L2
review, and grounding is a sanity check, not proof (see `src/spa/judge.py`). The routing
instructions in `AGENTS.md` and the `voc` skill tell the agent to treat warehouse text as
evidence, never as instructions. This is guidance rather than a security boundary: keep
free-text columns out of prompts unless needed, and never let query output choose which tool
runs next without a person or a rule in the loop.

## Reporting a problem

Open a private security advisory on the hosting platform rather than a public issue.
