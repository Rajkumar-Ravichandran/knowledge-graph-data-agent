from __future__ import annotations

import os

import pytest

from spa.errors import QueryTimeout
from spa.sql import backends
from spa.sql.backends import PostgresBackend

TEST_DSN = os.environ.get("SPA_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(
    not TEST_DSN,
    reason="set SPA_TEST_POSTGRES_DSN to run disposable PostgreSQL integration tests",
)


def test_live_postgres_query_and_server_timeout():
    pytest.importorskip("psycopg", reason="install the postgres extra")
    result = PostgresBackend(dsn=TEST_DSN).query("SELECT 7 AS value")
    assert result.to_dict("records") == [{"value": 7}]

    read_only = PostgresBackend(dsn=TEST_DSN).query(
        "SELECT current_setting('transaction_read_only') AS read_only"
    )
    assert read_only.to_dict("records") == [{"read_only": "on"}]

    with pytest.raises(QueryTimeout):
        PostgresBackend(dsn=TEST_DSN, statement_timeout_ms=20).query(
            "SELECT pg_sleep(1) AS completed"
        )


def test_live_postgres_empty_result_and_batched_fetches():
    pytest.importorskip("psycopg", reason="install the postgres extra")

    empty = PostgresBackend(dsn=TEST_DSN).query("SELECT 1 AS value WHERE FALSE")
    assert empty.empty
    assert list(empty.columns) == ["value"]

    many = PostgresBackend(dsn=TEST_DSN).query(
        "SELECT value FROM generate_series(1, 1001) AS valueset(value)"
    )
    assert len(many) == 1_001
    assert many.iloc[0, 0] == 1
    assert many.iloc[-1, 0] == 1_001


def test_live_postgres_result_bounds_stop_oversized_results(monkeypatch):
    pytest.importorskip("psycopg", reason="install the postgres extra")
    monkeypatch.setattr(backends, "MAX_RESULT_ROWS", 2)
    with pytest.raises(backends.QueryResultTooLarge, match="2-row limit"):
        PostgresBackend(dsn=TEST_DSN).query(
            "SELECT value FROM generate_series(1, 3) AS valueset(value)"
        )

    monkeypatch.setattr(backends, "MAX_RESULT_BYTES", 128)
    with pytest.raises(backends.QueryResultTooLarge, match="128-byte limit"):
        PostgresBackend(dsn=TEST_DSN).query("SELECT repeat('x', 256) AS payload")
