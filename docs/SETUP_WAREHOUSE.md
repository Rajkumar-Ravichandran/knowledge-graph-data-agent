# Setting up a warehouse backend

The template runs on a bundled DuckDB demo. To answer questions from your own data you add a
**backend**: a small adapter that executes one SQL string and returns a pandas DataFrame.
Everything that keeps the agent safe and correct (the read-only guard, the query contract, the
cache, retries, tracing) runs before the backend, in `spa.sql.executor.run_sql`, so a new
backend inherits it without extra work.

DuckDB, PostgreSQL, BigQuery, and Snowflake are implemented. Databricks remains a stub.
PostgreSQL, BigQuery, and Snowflake support are optional and require their matching extras. All
connection values on this page are placeholders.

## 1. How a backend is chosen

`spa.sql.backends.get_backend()` decides, in this order:

1. The backend name: `$SPA_BACKEND`, else `backend:` in the config file, else `duckdb`.
2. The config file: `$SPA_WAREHOUSE_CONFIG`, else `config/warehouse.yaml`.
3. The settings: the mapping under that name in the config file, with every `${NAME}`
   replaced by the environment variable `NAME` (an unset variable becomes an empty string).
4. The implementation: a backend registered with `register_backend` wins; then the built-in
   DuckDB, PostgreSQL, BigQuery, or Snowflake backend; then a stub for `databricks`.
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
  password: ${SNOWFLAKE_PASSWORD}
  warehouse: ${SNOWFLAKE_WAREHOUSE}
  database: ${SNOWFLAKE_DATABASE}
  schema: ${SNOWFLAKE_SCHEMA}
  role: ${SNOWFLAKE_ROLE}       # optional
  timeout_s: 60
  login_timeout_s: 20
  network_timeout_s: 20

bigquery:
  project: ${BIGQUERY_PROJECT}
  dataset: ${BIGQUERY_DATASET}
  maximum_bytes_billed: 1000000000
  timeout_s: 60

postgres:
  dsn: ${POSTGRES_DSN}
  statement_timeout_ms: 60000
  connect_timeout_s: 10
```

Keep only `${NAME}` placeholders in this file. Values come from the environment, a git-ignored
`.env` (see `.env.example`), or your secret manager.

Selecting the remaining Databricks stub without implementing it gives:

```text
error: The databricks backend is a stub. Unset settings: server_hostname, http_path,
access_token. Implement StubBackend.query for databricks in src/spa/sql/backends.py using
databricks-sql-connector; read credentials from the environment via config/warehouse.yaml,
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

## 3. Use the built-in PostgreSQL adapter

Install the optional driver and set `backend: postgres`:

```bash
python -m pip install '.[postgres]'
export POSTGRES_DSN='postgresql://<user>:<password>@<host>:5432/<database>'
```

The adapter starts a read-only transaction, applies `statement_timeout_ms` on the server, and
uses a server-side cursor. It rejects results above the shared 100,000-row or 32 MiB estimated
DataFrame-size limits. It checks each 1,000-row batch after fetch. This bounds accepted result
size, but it does not guarantee peak process memory stays below 32 MiB for a large batch or one
large row. Set `connect_timeout_s` to bound connection setup. Use a database role that can read
only the tables in the knowledge graph. The read-only transaction is an additional guard. The
adapter does not enable result caching because it has no reliable snapshot identity.

After the live tables have reviewed table nodes in the knowledge graph, run the built-in commands:

```bash
spa sql --sql 'SELECT COUNT(*) AS n FROM analytics.orders'
spa kg draft-table analytics.orders
spa kg drift
```

For local integration testing, set `SPA_TEST_POSTGRES_DSN` to a PostgreSQL database and run
`pytest tests/test_postgres_integration.py`. The tests run read-only queries and do not create
or change database objects. They are skipped when the variable is unset. Do not point the
tests at a production service.

## 4. Use the BigQuery adapter

Install the optional driver and set a Google Cloud project. The client uses Application Default
Credentials. The adapter submits standard SQL with a maximum bytes billed cap and a query timeout.
The default cap is 1 GB; lower it to control query cost. The adapter limits returned results to
the shared 100,000-row or 32 MiB estimated DataFrame-size limits. Use a Google Cloud identity with
read-only access to the documented tables. The adapter does not enable result caching because it
has no reliable snapshot identity.

```bash
python -m pip install '.[bigquery]'
gcloud auth application-default login
export BIGQUERY_PROJECT='<billing-project>'
export BIGQUERY_DATASET='<default-dataset>'
```

Set `maximum_bytes_billed` and `timeout_s` under `bigquery` in `config/warehouse.yaml` to change
the defaults. Fully qualified table names can omit `dataset`.

## 5. Use the built-in Snowflake adapter

Install the optional connector and set `backend: snowflake`. Keep all credentials in environment
variables or a secret manager. The configured Snowflake role must have only the required `SELECT`
privileges. The SQL executor guard is an additional control; the adapter does not grant or verify
warehouse permissions.

```bash
python -m pip install -e '.[snowflake]'
export SNOWFLAKE_ACCOUNT='<account>'
export SNOWFLAKE_USER='<user>'
export SNOWFLAKE_PASSWORD='<password>'
export SNOWFLAKE_WAREHOUSE='<warehouse>'
export SNOWFLAKE_DATABASE='<database>'
export SNOWFLAKE_SCHEMA='<schema>'
# Optional:
export SNOWFLAKE_ROLE='<read-only-role>'
```

The adapter applies login, network, and query timeouts. It fetches in batches and enforces the
shared 100,000-row and 32 MiB estimated DataFrame-size limits. It does not enable result caching
because it has no reliable snapshot identity. `spa doctor` checks settings and driver presence
without connecting. Use a real query through `spa sql` to verify an account. Local tests use a
fake driver and do not require a Snowflake account.

## 6. Write and register another adapter

Keep the adapter in your own module, outside `src/spa/`, so template updates do not conflict
with it.

For a custom adapter, implement the `Backend` interface in the table above. Use the driver's
parameter APIs for settings, and do not log DSNs or credentials. The implementation must use a
read-only role and transaction, apply a server-side statement timeout, fetch incrementally,
enforce both shared result limits, and raise `QueryTimeout` or `ConnectionError` for the
matching failure classes. Do not add a `cache_token()` unless it identifies both the source and
an immutable data revision.

```python
# my_pkg/warehouse.py
from my_pkg.backend import CustomBackend
from spa.sql.backends import register_backend

register_backend("custom_warehouse", CustomBackend)
```

Registering under an existing name replaces that built-in backend. You can also use a new
name and add a matching section to the config file.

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
python spa_local.py doctor            # "warehouse backend  custom_warehouse"
```

The alternative is to edit `src/spa/sql/backends.py` directly, but then you carry a change to
the template's code.

## 7. Configure a custom adapter

1. Put the backend's settings in `config/warehouse.yaml` (or in a separate file you point
   `SPA_WAREHOUSE_CONFIG` at), using `${NAME}` placeholders only:

   ```yaml
   backend: postgres
   postgres:
     dsn: ${POSTGRES_DSN}
     statement_timeout_ms: 60000
     connect_timeout_s: 10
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

## 8. Things that change with a real warehouse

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

## 9. Checklist

- [ ] The role can only `SELECT` the tables the graph documents.
- [ ] A server-side statement timeout is set.
- [ ] `config/warehouse.yaml` and the repository contain no hostnames, tokens or passwords
      (`spa scan` reports 0 findings).
- [ ] `spa sql --sql "SELECT 1 AS ok"` works through your entry point.
- [ ] Every table the agent should read has a reviewed table node, and `spa kg drift` is clean.
- [ ] `make check` still passes.
