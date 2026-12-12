# Setting up a warehouse backend

The template runs on a bundled DuckDB demo. To answer questions from your own data you add a
**backend**: a small adapter that executes one SQL string and returns a pandas DataFrame.
Everything that keeps the agent safe and correct (the read-only guard, the query contract, the
cache, retries, tracing) runs before the backend, in `spa.sql.executor.run_sql`, so a new
backend inherits it without extra work.

Only DuckDB is implemented. Databricks, Snowflake, BigQuery and Postgres are stubs that raise
a message saying what to implement. All values on this page are placeholders.

## 1. How a backend is chosen

`spa.sql.backends.get_backend()` decides, in this order:

1. The backend name: `$SPA_BACKEND`, else `backend:` in the config file, else `duckdb`.
2. The config file: `$SPA_WAREHOUSE_CONFIG`, else `config/warehouse.yaml`.
3. The settings: the mapping under that name in the config file, with every `${NAME}`
   replaced by the environment variable `NAME` (an unset variable becomes an empty string).
4. The implementation: a backend registered with `register_backend` wins; then the built-in
   DuckDB backend; then a stub for `databricks`, `snowflake`, `bigquery` and `postgres`.
   Any other name fails with `Unknown backend '<name>'. Choose from [...]`.

`config/warehouse.yaml` ships like this:

```yaml
backend: duckdb

duckdb:
  path: ${SPA_DEMO_DB}        # empty means $SPA_HOME/demo/acme.duckdb
  timeout_s: 60

databricks:
  server_hostname: ${DATABRICKS_SERVER_HOSTNAME}
  http_path: ${DATABRICKS_HTTP_PATH}
  access_token: ${DATABRICKS_TOKEN}

snowflake:
  account: ${SNOWFLAKE_ACCOUNT}
  user: ${SNOWFLAKE_USER}
  warehouse: ${SNOWFLAKE_WAREHOUSE}
  database: ${SNOWFLAKE_DATABASE}
  schema: ${SNOWFLAKE_SCHEMA}

bigquery:
  project: ${BIGQUERY_PROJECT}
  dataset: ${BIGQUERY_DATASET}

postgres:
  dsn: ${POSTGRES_DSN}
  statement_timeout_ms: 60000
```

Keep only `${NAME}` placeholders in this file. Values come from the environment, a git-ignored
`.env` (see `.env.example`), or your secret manager.

Selecting a stub without implementing it gives:

```text
error: The snowflake backend is a stub. Unset settings: account, user, warehouse, database,
schema. Implement StubBackend.query for snowflake in src/spa/sql/backends.py using
snowflake-connector-python; read credentials from the environment via config/warehouse.yaml,
never from the repo.
```

## 2. The adapter interface

A backend is any object with:

| Member | Type | Used for |
|---|---|---|
| `name` | `str` | Cache namespace, traces, `spa doctor` |
| `dialect` | `str` | The sqlglot dialect the guard and the contract parse with (`"snowflake"`, `"bigquery"`, `"postgres"`, `"databricks"`, `"duckdb"`, ...) |
| `query(sql: str) -> pandas.DataFrame` | method | Execute one already-checked statement |
| `cache_token() -> str` | optional method | Stable identity of the data source and snapshot; enables isolated query and schema caching |

The factory you register is called with the expanded settings mapping: `factory(settings:
dict) -> backend`. A class whose `__init__` takes `settings` works.

What the backend should do:

- Connect with a role that can only `SELECT` the documented tables. That role is the security
  boundary; the guard and the contract are defence in depth (see [SECURITY.md](SECURITY.md)).
- Set a statement timeout on the warehouse side as well as in the client.
- Raise `spa.errors.QueryTimeout` on a timeout and `spa.errors.BackendNotConfigured` when a
  required setting is empty. `ConnectionError`, `TimeoutError` and `OSError` are retried up to
  three times with backoff; SQL and contract errors never are.
- Never log or print connection strings, tokens or settings.

What it should not do: parse, rewrite or approve SQL. Everything it receives has already
passed the guard and the contract.

## 3. Write and register the adapter

Keep the adapter in your own module, outside `src/spa/`, so template updates do not conflict
with it.

This is the shape of a Postgres adapter. The connection call and option names are
placeholders; check your client library's documentation.

```python
# my_pkg/warehouse.py
import pandas as pd

from spa.errors import BackendNotConfigured
from spa.sql.backends import register_backend


class PostgresBackend:
    name = "postgres"
    dialect = "postgres"

    def __init__(self, settings: dict):
        self.dsn = settings.get("dsn") or ""
        self.timeout_ms = int(settings.get("statement_timeout_ms") or 60000)
        if not self.dsn:
            raise BackendNotConfigured("Set POSTGRES_DSN (see config/warehouse.yaml).")

    def query(self, sql: str) -> pd.DataFrame:
        import psycopg  # your client library

        with psycopg.connect(self.dsn) as con:           # a SELECT-only role
            con.execute(f"SET statement_timeout = {self.timeout_ms}")
            cur = con.execute(sql)
            columns = [c.name for c in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=columns)


register_backend("postgres", PostgresBackend)
```

Registering under `postgres` replaces the stub of the same name. You can also use a new name
and add a matching section to the config file.

The registration runs when the module is imported, so import it before anything calls the
executor. From your own agent or service, `import my_pkg.warehouse` at the top is enough. For
the `spa` command line, use a small wrapper:

```python
# spa_local.py
import sys

import my_pkg.warehouse  # noqa: F401  registers the backend
from spa.cli import main

sys.exit(main())
```

```bash
python spa_local.py sql --sql "SELECT 1 AS ok"
python spa_local.py doctor            # "warehouse backend  postgres"
```

The alternative is to replace the matching `StubBackend` entry in `src/spa/sql/backends.py`
directly. That is simpler, but you then carry a change to the template's code.

## 4. Configure it

1. Put the backend's settings in `config/warehouse.yaml` (or in a separate file you point
   `SPA_WAREHOUSE_CONFIG` at), using `${NAME}` placeholders only:

   ```yaml
   backend: postgres
   postgres:
     dsn: ${POSTGRES_DSN}
     statement_timeout_ms: 60000
   ```

2. Set the variables in your environment or `.env`:

   ```bash
   POSTGRES_DSN=postgresql://<user>:<password>@db.example.com:5432/<db>
   ```

3. Check the connection and the graph against it:

   ```bash
   python spa_local.py sql --sql "SELECT 1 AS ok"
   python spa_local.py kg draft-table <schema.table>     # stage a table node from the live columns
   python spa_local.py kg drift                          # compare every table node with the warehouse
   ```

`spa kg draft-table` and `spa kg drift` read column names with `SELECT * FROM <table> LIMIT 0`.
They apply the guard but not the contract (they read metadata, not rows). `spa kg drift`
always re-reads the live schema and stores it under `$SPA_HOME/cache/schemas/`;
`spa cache clear` empties that folder.

## 5. Things that change with a real warehouse

- **Table names.** A table node's `full_name` is what appears in `FROM` (for example
  `analytics.orders`). By default, the contract folds identifiers using ASCII case rules, as
  DuckDB does. For a backend that treats quoted identifiers as case-sensitive, call
  `run_sql(..., case_sensitive_quoted_identifiers=True)` or pass
  `--case-sensitive-quoted-identifiers` to `spa sql`. Quoted names then match the KG's exact
  case; unquoted names continue to use ASCII case folding.
- **Function denylist.** The guard rejects functions that read files, URLs or settings, with
  names for DuckDB, Postgres, Spark/Databricks, Snowflake and BigQuery. It is a denylist:
  review `_DENIED_FUNCTIONS` in `src/spa/sql/guard.py` for your warehouse.
- **SQL in the graph.** `spa kg validate` checks SQL patterns and mandatory-filter predicates
  with the configured backend's dialect. Built-in adapters provide their dialect without
  opening a warehouse connection. A registered adapter must expose a class-level `dialect` or
  set `<backend>.dialect` in `config/warehouse.yaml`. The builder writes portable SQL (`DATE
  'YYYY-MM-DD'`, `DATE_TRUNC`, `NULLIF`, `CASE`); check `spa metric <id> --show-sql` output
  against your warehouse too.
- **Tests and evals.** `tests/conftest.py` pins the DuckDB demo and clears `SPA_*` variables,
  so `make check` passes whatever backend you configure. The golden prompts check values
  from the demo data; add your own (see [EXTENDING.md](EXTENDING.md)).
- **Cache.** Caching is bypassed unless a backend returns a non-empty `cache_token()`. Include
  the tenant/source identity and a data revision (such as a load timestamp or snapshot id), so
  results cannot cross sources and a reloaded table gets a new cache namespace.

## 6. Checklist

- [ ] The role can only `SELECT` the tables the graph documents.
- [ ] A server-side statement timeout is set.
- [ ] `config/warehouse.yaml` and the repository contain no hostnames, tokens or passwords
      (`spa scan` reports 0 findings).
- [ ] `spa sql --sql "SELECT 1 AS ok"` works through your entry point.
- [ ] Every table the agent should read has a reviewed table node, and `spa kg drift` is clean.
- [ ] `make check` still passes.
