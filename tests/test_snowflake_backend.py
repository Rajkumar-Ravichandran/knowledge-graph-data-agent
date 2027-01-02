from __future__ import annotations

import builtins
import sys
from types import ModuleType, SimpleNamespace

import pytest

from spa.errors import BackendNotConfigured, QueryResultTooLarge, QueryTimeout
from spa.sql import backends


class FakeSnowflakeError(Exception):
    def __init__(self, message="driver error", *, errno=None):
        super().__init__(message)
        self.errno = errno


class FakeOperationalError(FakeSnowflakeError):
    pass


class FakeCursor:
    description = [SimpleNamespace(name="id"), SimpleNamespace(name="label")]

    def __init__(self, rows=(), error=None):
        self.rows = list(rows)
        self.error = error
        self.execute_args = None
        self.fetch_sizes = []
        self.closed = False

    def execute(self, sql, *, timeout):
        self.execute_args = (sql, timeout)
        if self.error:
            raise self.error

    def fetchmany(self, size):
        self.fetch_sizes.append(size)
        rows, self.rows = self.rows[:size], self.rows[size:]
        return rows

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor
        self.closed = False

    def cursor(self):
        return self.fake_cursor

    def close(self):
        self.closed = True


def install_fake_snowflake(monkeypatch, *, rows=(), error=None):
    cursor = FakeCursor(rows, error)
    connection = FakeConnection(cursor)
    calls = []

    def connect(**kwargs):
        calls.append(kwargs)
        return connection

    connector = ModuleType("snowflake.connector")
    connector.connect = connect
    connector.errors = SimpleNamespace(
        Error=FakeSnowflakeError,
        OperationalError=FakeOperationalError,
    )
    snowflake = ModuleType("snowflake")
    snowflake.connector = connector
    monkeypatch.setitem(sys.modules, "snowflake", snowflake)
    monkeypatch.setitem(sys.modules, "snowflake.connector", connector)
    return cursor, connection, calls


def configured_backend(**overrides):
    values = {
        "account": "acct",
        "user": "analyst",
        "password": "fixture",
        "warehouse": "reporting",
        "database": "analytics",
        "schema": "public",
        "role": "reader",
    }
    values.update(overrides)
    return backends.SnowflakeBackend(**values)


def test_snowflake_executes_with_timeouts_and_returns_bounded_frame(monkeypatch):
    cursor, connection, calls = install_fake_snowflake(monkeypatch, rows=[(7, "ok"), (8, "fine")])

    frame = configured_backend(timeout_s=9, login_timeout_s=4, request_timeout_s=6).query(
        "SELECT id, label FROM facts"
    )

    assert frame.to_dict("records") == [{"id": 7, "label": "ok"}, {"id": 8, "label": "fine"}]
    assert calls == [
        {
            "account": "acct",
            "user": "analyst",
            "password": "fixture",
            "warehouse": "reporting",
            "database": "analytics",
            "schema": "public",
            "login_timeout": 4,
            "request_timeout": 6,
            "query_timeout": 9,
            "autocommit": False,
            "role": "reader",
        }
    ]
    assert cursor.execute_args == ("SELECT id, label FROM facts", 9)
    assert cursor.fetch_sizes == [1_000, 1_000]
    assert cursor.closed and connection.closed


def test_snowflake_returns_empty_result_with_schema_and_optional_role(monkeypatch):
    cursor, _connection, calls = install_fake_snowflake(monkeypatch)

    frame = configured_backend(role="").query("SELECT id, label FROM facts")

    assert frame.empty and list(frame.columns) == ["id", "label"]
    assert "role" not in calls[0]
    assert cursor.closed


def test_snowflake_requires_credentials_and_positive_integer_timeouts():
    with pytest.raises(BackendNotConfigured, match="password"):
        configured_backend(password="").query("SELECT 1")
    with pytest.raises(BackendNotConfigured, match="timeout_s"):
        configured_backend(timeout_s=0).query("SELECT 1")
    with pytest.raises(BackendNotConfigured, match="login_timeout_s"):
        configured_backend(login_timeout_s=True).query("SELECT 1")


def test_snowflake_explains_missing_optional_driver(monkeypatch):
    original_import = builtins.__import__

    def import_without_snowflake(name, *args, **kwargs):
        if name == "snowflake.connector":
            raise ImportError("driver missing")
        return original_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "snowflake.connector", raising=False)
    monkeypatch.delitem(sys.modules, "snowflake", raising=False)
    monkeypatch.setattr(builtins, "__import__", import_without_snowflake)
    with pytest.raises(BackendNotConfigured, match="Snowflake support is optional"):
        configured_backend().query("SELECT 1")


def test_snowflake_enforces_row_and_result_size_limits(monkeypatch):
    install_fake_snowflake(monkeypatch, rows=[(1, "one"), (2, "two"), (3, "three")])
    monkeypatch.setattr(backends, "MAX_RESULT_ROWS", 2)
    with pytest.raises(QueryResultTooLarge, match="2-row limit"):
        configured_backend().query("SELECT id, label FROM facts")

    install_fake_snowflake(monkeypatch, rows=[(1, "one")])
    monkeypatch.setattr(backends, "MAX_RESULT_ROWS", 100_000)
    monkeypatch.setattr(backends, "MAX_RESULT_BYTES", 1)
    with pytest.raises(QueryResultTooLarge, match="1-byte limit"):
        configured_backend().query("SELECT id, label FROM facts")


def test_snowflake_maps_timeout_and_hides_driver_details(monkeypatch):
    cursor, connection, _calls = install_fake_snowflake(
        monkeypatch, error=FakeSnowflakeError("sensitive query detail", errno=604)
    )
    with pytest.raises(QueryTimeout, match="Snowflake query exceeded 60s") as error:
        configured_backend().query("SELECT 1")
    assert "sensitive query detail" not in str(error.value)
    assert cursor.closed and connection.closed


def test_snowflake_maps_connection_errors_without_credentials(monkeypatch):
    _cursor, connection, _calls = install_fake_snowflake(
        monkeypatch, error=FakeOperationalError("password=private-value")
    )
    with pytest.raises(ConnectionError, match="Snowflake connection failed") as error:
        configured_backend().query("SELECT 1")
    assert "private-value" not in str(error.value)
    assert connection.closed


def test_snowflake_hides_other_driver_errors(monkeypatch):
    cursor, connection, _calls = install_fake_snowflake(
        monkeypatch, error=FakeSnowflakeError("password=private-value", errno=1000)
    )
    with pytest.raises(BackendNotConfigured, match="Snowflake rejected the query") as error:
        configured_backend().query("SELECT 1")
    assert "private-value" not in str(error.value)
    assert cursor.closed and connection.closed


def test_snowflake_backend_is_selected_and_reports_its_dialect(monkeypatch):
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    backend = backends.get_backend(
        config={
            "backend": "snowflake",
            "snowflake": {
                "account": "acct",
                "user": "analyst",
                "password": "fixture",
                "warehouse": "reporting",
                "database": "analytics",
                "schema": "public",
                "timeout_s": 45,
                "request_timeout_s": 11,
            },
        }
    )
    assert isinstance(backend, backends.SnowflakeBackend)
    assert backend.timeout_s == 45
    assert backend.request_timeout_s == 11
    assert (
        backends.configured_dialect(config={"backend": "snowflake", "snowflake": {}}) == "snowflake"
    )


def test_snowflake_keeps_legacy_network_timeout_config(monkeypatch):
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    _cursor, _connection, calls = install_fake_snowflake(monkeypatch)
    backend = backends.get_backend(
        config={
            "backend": "snowflake",
            "snowflake": {
                "account": "acct",
                "user": "analyst",
                "password": "fixture",
                "warehouse": "reporting",
                "database": "analytics",
                "schema": "public",
                "network_timeout_s": 7,
            },
        }
    )

    backend.query("SELECT 1")

    assert calls[0]["request_timeout"] == 7
    assert "network_timeout" not in calls[0]
