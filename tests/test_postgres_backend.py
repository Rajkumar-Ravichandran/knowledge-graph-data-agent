from __future__ import annotations

import builtins
import sys
from types import ModuleType, SimpleNamespace

import pytest

from spa.errors import BackendNotConfigured, QueryResultTooLarge, QueryTimeout
from spa.sql import backends


class FakeCursor:
    def __init__(self, *, name=None, rows=(), connection=None):
        self.name = name
        self.rows = list(rows)
        self.connection = connection
        self.description = None
        self.executed = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self.name is not None:
            self.description = [SimpleNamespace(name="id"), SimpleNamespace(name="label")]

    def fetchmany(self, _size):
        if self.connection and self.connection.cancel_on_fetch:
            raise self.connection.psycopg.errors.QueryCanceled("cancelled")
        rows, self.rows = self.rows, []
        return rows


class FakeConnection:
    def __init__(self, psycopg, rows=(), *, cancel_on_fetch=False):
        self.psycopg = psycopg
        self.rows = rows
        self.cancel_on_fetch = cancel_on_fetch
        self.cursors = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True

    def cursor(self, name=None):
        cursor = FakeCursor(
            name=name,
            rows=self.rows if name is not None else (),
            connection=self,
        )
        self.cursors.append(cursor)
        return cursor


def install_fake_psycopg(monkeypatch, *, rows=(), cancel_on_fetch=False, connect_error=None):
    class OperationalError(Exception):
        pass

    class QueryCanceled(Exception):
        pass

    psycopg = ModuleType("psycopg")
    psycopg.errors = SimpleNamespace(QueryCanceled=QueryCanceled)
    psycopg.OperationalError = OperationalError
    connection = FakeConnection(psycopg, rows, cancel_on_fetch=cancel_on_fetch)
    calls = []

    def connect(*args, **kwargs):
        calls.append((args, kwargs))
        if connect_error:
            if isinstance(connect_error, tuple):
                error = OperationalError(connect_error[0])
                error.sqlstate = connect_error[1]
                raise error
            raise (
                OperationalError(connect_error) if isinstance(connect_error, str) else connect_error
            )
        return connection

    psycopg.connect = connect
    monkeypatch.setitem(sys.modules, "psycopg", psycopg)
    return psycopg, connection, calls


def test_postgres_backend_uses_read_only_transaction_timeout_and_server_cursor(monkeypatch):
    _psycopg, connection, calls = install_fake_psycopg(monkeypatch, rows=[(1, "one"), (2, "two")])
    backend = backends.PostgresBackend(
        dsn="postgresql://user:secret@localhost/db",
        statement_timeout_ms=1_500,
        connect_timeout_s=4,
    )

    result = backend.query("SELECT id, label FROM facts")

    assert result.to_dict("records") == [
        {"id": 1, "label": "one"},
        {"id": 2, "label": "two"},
    ]
    assert calls == [
        (("postgresql://user:secret@localhost/db",), {"connect_timeout": 4, "autocommit": False})
    ]
    setup_cursor, query_cursor = connection.cursors
    assert setup_cursor.executed == [
        ("SET TRANSACTION READ ONLY", None),
        ("SELECT set_config('statement_timeout', %s, true)", ("1500ms",)),
    ]
    assert query_cursor.name.startswith("spa_")
    assert query_cursor.executed == [("SELECT id, label FROM facts", None)]
    assert connection.closed and setup_cursor.closed and query_cursor.closed
    assert not hasattr(backend, "cache_token")


def test_postgres_backend_requires_dsn_before_connecting():
    with pytest.raises(BackendNotConfigured, match="PostgreSQL DSN is not configured"):
        backends.PostgresBackend().query("SELECT 1")


def test_postgres_backend_explains_missing_optional_driver(monkeypatch):
    original_import = builtins.__import__

    def import_without_psycopg(name, *args, **kwargs):
        if name == "psycopg":
            raise ImportError("driver missing")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_psycopg)
    with pytest.raises(BackendNotConfigured, match=r"psycopg\[binary\]"):
        backends.PostgresBackend(dsn="postgresql://localhost/db").query("SELECT 1")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("statement_timeout_ms", 0, "statement_timeout_ms"),
        ("statement_timeout_ms", True, "statement_timeout_ms"),
        ("connect_timeout_s", -1, "connect_timeout_s"),
        ("connect_timeout_s", 1.5, "connect_timeout_s"),
    ],
)
def test_postgres_backend_rejects_invalid_timeouts(field, value, message):
    with pytest.raises(BackendNotConfigured, match=message):
        backends.PostgresBackend(dsn="postgresql://localhost/db", **{field: value}).query(
            "SELECT 1"
        )


def test_postgres_backend_enforces_row_limit(monkeypatch):
    install_fake_psycopg(monkeypatch, rows=[(1, "one"), (2, "two"), (3, "three")])
    monkeypatch.setattr(backends, "MAX_RESULT_ROWS", 2)

    with pytest.raises(QueryResultTooLarge, match="2-row limit"):
        backends.PostgresBackend(dsn="postgresql://localhost/db").query(
            "SELECT id, label FROM facts"
        )


def test_postgres_backend_enforces_byte_limit(monkeypatch):
    install_fake_psycopg(monkeypatch, rows=[(1, "one")])
    monkeypatch.setattr(backends, "MAX_RESULT_BYTES", 1)

    with pytest.raises(QueryResultTooLarge, match="1-byte limit"):
        backends.PostgresBackend(dsn="postgresql://localhost/db").query(
            "SELECT id, label FROM facts"
        )


def test_postgres_backend_maps_server_timeout(monkeypatch):
    install_fake_psycopg(monkeypatch, cancel_on_fetch=True)

    with pytest.raises(QueryTimeout, match="exceeded 60000ms"):
        backends.PostgresBackend(dsn="postgresql://localhost/db").query("SELECT pg_sleep(1)")


def test_postgres_backend_hides_connection_details(monkeypatch):
    install_fake_psycopg(monkeypatch, connect_error="password=private-value")

    with pytest.raises(ConnectionError, match="PostgreSQL connection failed") as captured:
        backends.PostgresBackend(dsn="postgresql://user:private-value@localhost/db").query(
            "SELECT 1"
        )
    assert "private-value" not in str(captured.value)


def test_postgres_authentication_errors_are_not_retried_as_network_failures(monkeypatch):
    install_fake_psycopg(
        monkeypatch,
        connect_error=("password=private-value", "28P01"),
    )

    with pytest.raises(
        BackendNotConfigured, match="PostgreSQL rejected the connection"
    ) as captured:
        backends.PostgresBackend(dsn="postgresql://user:private-value@localhost/db").query(
            "SELECT 1"
        )
    assert "private-value" not in str(captured.value)


def test_postgres_config_selects_the_builtin_backend_without_connecting(monkeypatch):
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    backend = backends.get_backend(
        config={
            "backend": "postgres",
            "postgres": {
                "dsn": "postgresql://localhost/db",
                "statement_timeout_ms": 500,
                "connect_timeout_s": 2,
            },
        }
    )

    assert isinstance(backend, backends.PostgresBackend)
    assert backend.dialect == "postgres"
    assert backend.statement_timeout_ms == 500
    assert backend.connect_timeout_s == 2
    assert backends.configured_dialect(config={"backend": "postgres", "postgres": {}}) == "postgres"
