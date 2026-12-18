---
name: warehouse
description: Configure and use the warehouse backend behind the SQL executor - the offline DuckDB demo by default, the optional read-only PostgreSQL adapter, or a custom/cloud warehouse adapter (Databricks, Snowflake, BigQuery stubs). Use for "connect to my warehouse", "switch backend", "set up PostgreSQL", "set up Snowflake", "which database am I querying", "spa sql fails to connect", or when adapting the template to real data.
---

# warehouse

## When to use

Setting up or switching the backend that `spa sql`, `spa metric` and `spa rca` run against,
or diagnosing a connection problem. Writing queries is the `sql` skill's job.

## How it fits together

- All queries go through the executor in `spa.sql.executor`; it applies the read-only guard
  and the query contract, then hands the SQL to a backend from `spa.sql.backends`.
- The backend is chosen by `config/warehouse.yaml` or the `SPA_BACKEND` environment
  variable. The default is `duckdb`, reading the synthetic demo database (`spa data generate`).
- PostgreSQL is an optional built-in adapter. It uses a read-only transaction, a server-side
  statement timeout, a server-side cursor, and the shared result bounds. Install it with
  `python -m pip install '.[postgres]'`, then provide `POSTGRES_DSN` through the environment.
- Databricks, Snowflake and BigQuery are stubs. They read settings from the environment but
  have no connection implementation.

## Gates

1. **Credentials only from the environment** (or the user's secret manager). Never write a
   host, token, password or account id into the repository, a skill, a command or an output.
   `.env.example` shows the variable names with placeholders.
2. **Read-only access.** Use a warehouse role that can only read. The executor's guard is a
   second line of defence, not the first.
3. **Never bypass the executor.** Do not open a driver connection directly, even to "just
   check" something.
4. **Table nodes match the warehouse.** When pointing at real data, draft table nodes from the
   live schema (`spa new-domain`, the `new-domain` skill) and stage them for review; do not
   edit the demo nodes to fit.

## Steps

1. Check the current state: `spa doctor` reports the configured backend, whether its settings
   are present and whether a trivial query runs.
2. Demo backend: `spa data generate`, then `spa sql "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE"`.
3. PostgreSQL: install the optional driver, set `backend: postgres` and `POSTGRES_DSN`, then
   rerun `spa doctor` and the count query. Other cloud backends remain stubs. If a user asks
   for one, say so and point at `spa.sql.backends`.
4. On a connection error, report the error class and message without echoing settings.

## Output

Backend in use, configuration source (file or environment variable names, never values),
doctor result, and the test query result.
