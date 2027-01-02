"""Warehouse backends. DuckDB, PostgreSQL, BigQuery, and Snowflake are implemented.

A backend only executes SQL. Safety (the guard) and correctness (the contract) run before it,
in `spa.sql.executor`, so a new backend inherits both for free.

Settings come from `config/warehouse.yaml` (or `$SPA_WAREHOUSE_CONFIG`), with `${NAME}`
placeholders expanded from the environment, so credentials never live in the repo.
"""

from __future__ import annotations

import math
import os
import re
import threading
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import duckdb
import pandas as pd
import yaml

from spa.errors import BackendNotConfigured, QueryResultTooLarge, QueryTimeout
from spa.paths import REPO_ROOT, demo_db
from spa.sql.duckdb_safe import connect_readonly

_PLACEHOLDER = re.compile(r"\$\{([A-Z0-9_]+)\}")
MAX_RESULT_ROWS = 100_000
MAX_RESULT_BYTES = 32 * 1024 * 1024


def result_size_bytes(df: pd.DataFrame) -> int:
    """Estimate the in-memory size of a result, including Python string payloads."""
    return int(df.memory_usage(index=True, deep=True).sum())


class Backend(Protocol):
    name: str
    dialect: str

    def query(self, sql: str) -> pd.DataFrame: ...


def config_path() -> Path:
    return Path(os.environ.get("SPA_WAREHOUSE_CONFIG", REPO_ROOT / "config" / "warehouse.yaml"))


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return _PLACEHOLDER.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def load_config(path: Path | None = None) -> dict[str, Any]:
    path = Path(path or config_path())
    if not path.exists():
        return {"backend": "duckdb"}
    return _expand(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


@dataclass
class DuckDBBackend:
    path: Path | None = None
    timeout_s: float = 60.0
    name: str = "duckdb"
    dialect: str = "duckdb"

    def cache_token(self) -> str:
        """Identity of the data behind this backend, so regenerated data is never served stale."""
        path = Path(self.path or demo_db())
        try:
            return f"{path.resolve()}:{path.stat().st_mtime_ns}"
        except OSError:
            return str(path)

    def query(self, sql: str) -> pd.DataFrame:
        path = Path(self.path or demo_db())
        if not path.exists():
            raise BackendNotConfigured(
                f"Demo warehouse not found at {path}. Run `spa data generate` first."
            )
        con = connect_readonly(path)
        timer = threading.Timer(self.timeout_s, con.interrupt)
        timer.start()
        try:
            cursor = con.execute(sql)
            chunks = []
            row_count = 0
            result_bytes = 0
            while True:
                chunk = cursor.fetch_df_chunk(1)
                if chunk.empty:
                    break
                row_count += len(chunk)
                if row_count > MAX_RESULT_ROWS:
                    raise QueryResultTooLarge(
                        f"Query result exceeds the {MAX_RESULT_ROWS:,}-row limit. "
                        "Filter or aggregate the query before retrying."
                    )
                result_bytes += result_size_bytes(chunk)
                if result_bytes > MAX_RESULT_BYTES:
                    raise QueryResultTooLarge(
                        f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                        "Filter or aggregate the query, or shorten large text columns."
                    )
                chunks.append(chunk)
            result = (
                pd.concat(chunks, ignore_index=True)
                if len(chunks) > 1
                else (chunks[0] if chunks else cursor.fetch_df())
            )
            if result_size_bytes(result) > MAX_RESULT_BYTES:
                raise QueryResultTooLarge(
                    f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                    "Filter or aggregate the query, or shorten large text columns."
                )
            return result
        except duckdb.InterruptException as e:
            raise QueryTimeout(f"Query exceeded {self.timeout_s:.0f}s") from e
        finally:
            timer.cancel()
            con.close()


@dataclass
class PostgresBackend:
    """Read-only PostgreSQL adapter with server-side cursors and bounded result frames."""

    dsn: str = ""
    statement_timeout_ms: int = 60_000
    connect_timeout_s: int = 10
    name: str = "postgres"
    dialect: str = "postgres"

    def query(self, sql: str) -> pd.DataFrame:
        if not isinstance(self.dsn, str) or not self.dsn.strip():
            raise BackendNotConfigured(
                "PostgreSQL DSN is not configured. Set postgres.dsn in "
                "config/warehouse.yaml using a ${POSTGRES_DSN} environment placeholder."
            )
        if (
            isinstance(self.statement_timeout_ms, bool)
            or not isinstance(self.statement_timeout_ms, int)
            or self.statement_timeout_ms < 1
        ):
            raise BackendNotConfigured("postgres.statement_timeout_ms must be a positive integer.")
        if (
            isinstance(self.connect_timeout_s, bool)
            or not isinstance(self.connect_timeout_s, int)
            or self.connect_timeout_s < 1
        ):
            raise BackendNotConfigured("postgres.connect_timeout_s must be a positive integer.")

        try:
            import psycopg
        except ImportError as exc:
            raise BackendNotConfigured(
                'PostgreSQL support is optional. Install it with `pip install "psycopg[binary]"` '
                "or install this project's postgres extra."
            ) from exc

        try:
            with psycopg.connect(
                self.dsn,
                connect_timeout=self.connect_timeout_s,
                autocommit=False,
            ) as connection:
                with connection.cursor() as setup_cursor:
                    setup_cursor.execute("SET TRANSACTION READ ONLY")
                    setup_cursor.execute(
                        "SELECT set_config('statement_timeout', %s, true)",
                        (f"{self.statement_timeout_ms}ms",),
                    )

                columns: list[str] | None = None
                chunks: list[pd.DataFrame] = []
                row_count = 0
                result_bytes = 0
                with connection.cursor(name=f"spa_{os.urandom(12).hex()}") as cursor:
                    cursor.execute(sql)
                    if cursor.description is not None:
                        columns = [column.name for column in cursor.description]
                    while True:
                        rows = cursor.fetchmany(1_000)
                        if not rows:
                            break
                        chunk = pd.DataFrame.from_records(rows, columns=columns)
                        row_count += len(chunk)
                        if row_count > MAX_RESULT_ROWS:
                            raise QueryResultTooLarge(
                                f"Query result exceeds the {MAX_RESULT_ROWS:,}-row limit. "
                                "Filter or aggregate the query before retrying."
                            )
                        result_bytes += result_size_bytes(chunk)
                        if result_bytes > MAX_RESULT_BYTES:
                            raise QueryResultTooLarge(
                                f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                                "Filter or aggregate the query, or shorten large text columns."
                            )
                        chunks.append(chunk)

                if not chunks:
                    return pd.DataFrame(columns=columns)
                result = pd.concat(chunks, ignore_index=True) if len(chunks) > 1 else chunks[0]
                if result_size_bytes(result) > MAX_RESULT_BYTES:
                    raise QueryResultTooLarge(
                        f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                        "Filter or aggregate the query, or shorten large text columns."
                    )
                return result
        except psycopg.errors.QueryCanceled as exc:
            raise QueryTimeout(f"PostgreSQL query exceeded {self.statement_timeout_ms}ms.") from exc
        except psycopg.OperationalError as exc:
            message = (
                "PostgreSQL connection failed. Check the DSN, network access, and credentials."
            )
            sqlstate = getattr(exc, "sqlstate", None)
            if sqlstate is None or str(sqlstate).startswith("08"):
                raise ConnectionError(message) from exc
            raise BackendNotConfigured(
                "PostgreSQL rejected the connection. Check the credentials and database role."
            ) from exc


@dataclass
class BigQueryBackend:
    """BigQuery adapter with a billed-bytes cap and bounded pandas results."""

    project: str = ""
    dataset: str = ""
    maximum_bytes_billed: int = 1_000_000_000
    timeout_s: float = 60.0
    name: str = "bigquery"
    dialect: str = "bigquery"

    def query(self, sql: str) -> pd.DataFrame:
        if not isinstance(self.project, str) or not self.project.strip():
            raise BackendNotConfigured(
                "BigQuery project is not configured. Set bigquery.project in "
                "config/warehouse.yaml using a ${BIGQUERY_PROJECT} environment placeholder."
            )
        if (
            isinstance(self.maximum_bytes_billed, bool)
            or not isinstance(self.maximum_bytes_billed, int)
            or self.maximum_bytes_billed < 1
        ):
            raise BackendNotConfigured("bigquery.maximum_bytes_billed must be a positive integer.")
        timeout_is_finite = False
        if isinstance(self.timeout_s, bool) or not isinstance(self.timeout_s, (int, float)):
            raise BackendNotConfigured("bigquery.timeout_s must be a positive number.")
        try:
            timeout_is_finite = math.isfinite(float(self.timeout_s))
        except OverflowError:
            pass
        if not timeout_is_finite or self.timeout_s <= 0:
            raise BackendNotConfigured("bigquery.timeout_s must be a positive number.")

        try:
            from google.cloud import bigquery
        except ImportError as exc:
            raise BackendNotConfigured(
                "BigQuery support is optional. Install it with `pip install '.[bigquery]'`."
            ) from exc

        client = None
        try:
            client = bigquery.Client(project=self.project.strip())
            default_dataset = (
                bigquery.DatasetReference(self.project.strip(), self.dataset)
                if self.dataset
                else None
            )
            job_config = bigquery.QueryJobConfig(
                maximum_bytes_billed=self.maximum_bytes_billed,
                default_dataset=default_dataset,
                job_timeout_ms=int(self.timeout_s * 1_000),
            )
            job = client.query(sql, job_config=job_config)
            rows = job.result(
                timeout=self.timeout_s,
                page_size=1_000,
                max_results=MAX_RESULT_ROWS + 1,
            )
            columns = [field.name for field in rows.schema]
            chunks: list[pd.DataFrame] = []
            batch: list[list[Any]] = []
            row_count = 0
            result_bytes = 0
            for row in rows:
                batch.append(list(row))
                if len(batch) == 1_000:
                    frame = pd.DataFrame.from_records(batch, columns=columns)
                    row_count, result_bytes = self._check_chunk(frame, row_count, result_bytes)
                    chunks.append(frame)
                    batch.clear()
            if batch:
                frame = pd.DataFrame.from_records(batch, columns=columns)
                row_count, result_bytes = self._check_chunk(frame, row_count, result_bytes)
                chunks.append(frame)
            if not chunks:
                return pd.DataFrame(columns=columns)
            result = pd.concat(chunks, ignore_index=True) if len(chunks) > 1 else chunks[0]
            if result_size_bytes(result) > MAX_RESULT_BYTES:
                raise QueryResultTooLarge(
                    f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                    "Filter or aggregate the query, or shorten large text columns."
                )
            return result
        except TimeoutError as exc:
            raise QueryTimeout(f"BigQuery query exceeded {self.timeout_s:.0f}s.") from exc
        finally:
            if client is not None:
                client.close()

    @staticmethod
    def _check_chunk(frame: pd.DataFrame, row_count: int, result_bytes: int) -> tuple[int, int]:
        row_count += len(frame)
        if row_count > MAX_RESULT_ROWS:
            raise QueryResultTooLarge(
                f"Query result exceeds the {MAX_RESULT_ROWS:,}-row limit. "
                "Filter or aggregate the query before retrying."
            )
        result_bytes += result_size_bytes(frame)
        if result_bytes > MAX_RESULT_BYTES:
            raise QueryResultTooLarge(
                f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                "Filter or aggregate the query, or shorten large text columns."
            )
        return row_count, result_bytes


@dataclass
class SnowflakeBackend:
    """Snowflake adapter with client timeouts and bounded pandas results."""

    account: str = ""
    user: str = ""
    password: str = ""
    warehouse: str = ""
    database: str = ""
    schema: str = ""
    role: str = ""
    timeout_s: int = 60
    login_timeout_s: int = 20
    request_timeout_s: int = 20
    network_timeout_s: int | None = None  # Backward-compatible alias for request_timeout_s.
    name: str = "snowflake"
    dialect: str = "snowflake"

    def query(self, sql: str) -> pd.DataFrame:
        required = {
            "account": self.account,
            "user": self.user,
            "password": self.password,
            "warehouse": self.warehouse,
            "database": self.database,
            "schema": self.schema,
        }
        missing = [
            name
            for name, value in required.items()
            if not isinstance(value, str) or not value.strip()
        ]
        if missing:
            raise BackendNotConfigured(
                "Snowflake is not configured. Set these environment-backed warehouse settings: "
                + ", ".join(missing)
                + "."
            )
        request_timeout = (
            self.request_timeout_s if self.network_timeout_s is None else self.network_timeout_s
        )
        for name, value in (
            ("timeout_s", self.timeout_s),
            ("login_timeout_s", self.login_timeout_s),
            ("request_timeout_s", request_timeout),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise BackendNotConfigured(f"snowflake.{name} must be a positive integer.")

        try:
            import snowflake.connector
        except ImportError as exc:
            raise BackendNotConfigured(
                "Snowflake support is optional. Install it with `pip install -e '.[snowflake]'`."
            ) from exc

        connection = None
        cursor = None
        try:
            options = {
                "account": self.account.strip(),
                "user": self.user.strip(),
                "password": self.password,
                "warehouse": self.warehouse.strip(),
                "database": self.database.strip(),
                "schema": self.schema.strip(),
                "login_timeout": self.login_timeout_s,
                "request_timeout": request_timeout,
                "query_timeout": self.timeout_s,
                "autocommit": False,
            }
            if isinstance(self.role, str) and self.role.strip():
                options["role"] = self.role.strip()
            connection = snowflake.connector.connect(**options)
            cursor = connection.cursor()
            cursor.execute(sql, timeout=self.timeout_s)
            description = cursor.description or ()
            columns = [
                column.name if hasattr(column, "name") else column[0] for column in description
            ]
            chunks: list[pd.DataFrame] = []
            row_count = 0
            result_bytes = 0
            while True:
                rows = cursor.fetchmany(1_000)
                if not rows:
                    break
                frame = pd.DataFrame.from_records(rows, columns=columns)
                row_count, result_bytes = self._check_chunk(frame, row_count, result_bytes)
                chunks.append(frame)
            if not chunks:
                return pd.DataFrame(columns=columns)
            result = pd.concat(chunks, ignore_index=True) if len(chunks) > 1 else chunks[0]
            if result_size_bytes(result) > MAX_RESULT_BYTES:
                raise QueryResultTooLarge(
                    f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                    "Filter or aggregate the query, or shorten large text columns."
                )
            return result
        except snowflake.connector.errors.Error as exc:
            if getattr(exc, "errno", None) == 604:
                raise QueryTimeout(f"Snowflake query exceeded {self.timeout_s}s.") from exc
            if isinstance(exc, snowflake.connector.errors.OperationalError):
                raise ConnectionError(
                    "Snowflake connection failed. Check account, network, and authentication settings."
                ) from exc
            raise BackendNotConfigured(
                "Snowflake rejected the query or connection settings; check the configured role and SQL."
            ) from exc
        finally:
            if cursor is not None:
                with suppress(Exception):
                    cursor.close()
            if connection is not None:
                with suppress(Exception):
                    connection.close()

    @staticmethod
    def _check_chunk(frame: pd.DataFrame, row_count: int, result_bytes: int) -> tuple[int, int]:
        row_count += len(frame)
        if row_count > MAX_RESULT_ROWS:
            raise QueryResultTooLarge(
                f"Query result exceeds the {MAX_RESULT_ROWS:,}-row limit. "
                "Filter or aggregate the query before retrying."
            )
        result_bytes += result_size_bytes(frame)
        if result_bytes > MAX_RESULT_BYTES:
            raise QueryResultTooLarge(
                f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                "Filter or aggregate the query, or shorten large text columns."
            )
        return row_count, result_bytes


@dataclass
class StubBackend:
    """Placeholder for a real warehouse. Raises with what is missing and what to implement."""

    name: str
    dialect: str
    client: str
    settings: dict[str, Any] = field(default_factory=dict)

    def missing_settings(self) -> list[str]:
        return [k for k, v in self.settings.items() if v in ("", None)]

    def query(self, sql: str) -> pd.DataFrame:
        missing = self.missing_settings()
        need = f" Unset settings: {', '.join(missing)}." if missing else ""
        raise BackendNotConfigured(
            f"The {self.name} backend is a stub.{need} Implement StubBackend.query for "
            f"{self.name} in src/spa/sql/backends.py using {self.client}; read credentials from "
            "the environment via config/warehouse.yaml, never from the repo."
        )


_STUBS = {
    "databricks": ("databricks", "databricks-sql-connector"),
}
BACKENDS = ("duckdb", "postgres", "bigquery", "snowflake", *_STUBS)
_REGISTERED: dict[str, Any] = {}


def configured_dialect(name: str | None = None, config: dict[str, Any] | None = None) -> str:
    """Return the configured SQL dialect without constructing or connecting a backend.

    Built-in adapters have fixed dialects. Registered factories may expose a class-level
    ``dialect`` or provide one in their backend settings when it depends on runtime values.
    """
    config = config if config is not None else load_config()
    name = (name or os.environ.get("SPA_BACKEND") or config.get("backend") or "duckdb").lower()
    section = config.get(name)
    settings = section if isinstance(section, dict) else {}

    if name in _REGISTERED:
        dialect = settings.get("dialect") or getattr(_REGISTERED[name], "dialect", None)
        if not isinstance(dialect, str) or not dialect.strip():
            raise BackendNotConfigured(
                f"Registered backend {name!r} must expose a `dialect` or set "
                f"`{name}.dialect` in the warehouse config."
            )
        dialect = dialect.strip()
    elif name == "duckdb":
        dialect = "duckdb"
    elif name == "postgres":
        dialect = "postgres"
    elif name == "bigquery":
        dialect = "bigquery"
    elif name == "snowflake":
        dialect = "snowflake"
    elif name in _STUBS:
        dialect = _STUBS[name][0]
    else:
        known = sorted({*BACKENDS, *_REGISTERED})
        raise BackendNotConfigured(f"Unknown backend {name!r}. Choose from {known}.")

    try:
        import sqlglot

        sqlglot.Dialect.get_or_raise(dialect)
    except (TypeError, ValueError) as exc:
        raise BackendNotConfigured(
            f"Backend {name!r} has an unsupported SQL dialect {dialect!r}."
        ) from exc
    return dialect


def register_backend(name: str, factory: Any) -> None:
    """Make `factory(settings: dict) -> Backend` available as `backend: <name>`. Call it from
    your own module (for example `my_pkg/warehouse.py`) and import that module before use."""
    _REGISTERED[name.lower()] = factory


def get_backend(name: str | None = None, config: dict[str, Any] | None = None) -> Backend:
    config = config if config is not None else load_config()
    name = (name or os.environ.get("SPA_BACKEND") or config.get("backend") or "duckdb").lower()
    settings = dict(config.get(name) or {})
    if name in _REGISTERED:
        return _REGISTERED[name](settings)
    if name == "duckdb":
        return DuckDBBackend(
            path=Path(settings["path"]) if settings.get("path") else None,
            timeout_s=float(settings.get("timeout_s", 60)),
        )
    if name == "postgres":
        return PostgresBackend(
            dsn=str(settings.get("dsn") or ""),
            statement_timeout_ms=settings.get("statement_timeout_ms", 60_000),
            connect_timeout_s=settings.get("connect_timeout_s", 10),
        )
    if name == "bigquery":
        return BigQueryBackend(
            project=str(settings.get("project") or ""),
            dataset=str(settings.get("dataset") or ""),
            maximum_bytes_billed=settings.get("maximum_bytes_billed", 1_000_000_000),
            timeout_s=settings.get("timeout_s", 60),
        )
    if name == "snowflake":
        return SnowflakeBackend(
            account=str(settings.get("account") or ""),
            user=str(settings.get("user") or ""),
            password=str(settings.get("password") or ""),
            warehouse=str(settings.get("warehouse") or ""),
            database=str(settings.get("database") or ""),
            schema=str(settings.get("schema") or ""),
            role=str(settings.get("role") or ""),
            timeout_s=settings.get("timeout_s", 60),
            login_timeout_s=settings.get("login_timeout_s", 20),
            request_timeout_s=settings.get(
                "request_timeout_s", settings.get("network_timeout_s", 20)
            ),
        )
    if name in _STUBS:
        dialect, client = _STUBS[name]
        return StubBackend(name, dialect, client, settings)
    known = sorted({*BACKENDS, *_REGISTERED})
    raise BackendNotConfigured(f"Unknown backend {name!r}. Choose from {known}.")
