from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest

from spa.errors import BackendNotConfigured, QueryResultTooLarge, QueryTimeout
from spa.sql import backends


class FakeRows:
    schema = [SimpleNamespace(name="id"), SimpleNamespace(name="label")]

    def __init__(self, rows):
        self.rows = rows

    def __iter__(self):
        return iter(self.rows)


class FakeJob:
    def __init__(self, rows=(), error=None):
        self.rows = rows
        self.error = error
        self.result_calls = []

    def result(self, **kwargs):
        self.result_calls.append(kwargs)
        if self.error:
            raise self.error
        return FakeRows(self.rows)


def install_fake_bigquery(monkeypatch, *, rows=(), error=None):
    job = FakeJob(rows, error)
    client = SimpleNamespace(query_calls=[], closed=False)

    def query(sql, *, job_config):
        client.query_calls.append((sql, job_config))
        return job

    client.query = query
    client.close = lambda: setattr(client, "closed", True)

    class Client:
        def __new__(cls, *, project):
            client.project = project
            return client

    class QueryJobConfig:
        def __init__(self, **kwargs):
            self.values = kwargs

    bigquery = ModuleType("google.cloud.bigquery")
    bigquery.Client = Client
    bigquery.QueryJobConfig = QueryJobConfig
    bigquery.DatasetReference = lambda project, dataset: (project, dataset)
    google = ModuleType("google")
    google.__path__ = []
    cloud = ModuleType("google.cloud")
    cloud.__path__ = []
    cloud.bigquery = bigquery
    google.cloud = cloud
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.cloud", cloud)
    monkeypatch.setitem(sys.modules, "google.cloud.bigquery", bigquery)
    return client, job


def test_bigquery_uses_billing_cap_timeout_and_default_dataset(monkeypatch):
    client, job = install_fake_bigquery(monkeypatch, rows=[(1, "one")])
    backend = backends.BigQueryBackend(
        project="billing-project",
        dataset="analytics",
        maximum_bytes_billed=25_000,
        timeout_s=7,
    )

    result = backend.query("SELECT id, label FROM facts")

    assert result.to_dict("records") == [{"id": 1, "label": "one"}]
    assert client.project == "billing-project"
    sql, config = client.query_calls[0]
    assert sql == "SELECT id, label FROM facts"
    assert config.values == {
        "maximum_bytes_billed": 25_000,
        "default_dataset": ("billing-project", "analytics"),
        "job_timeout_ms": 7_000,
    }
    assert job.result_calls == [
        {
            "timeout": 7,
            "page_size": 1_000,
            "max_results": backends.MAX_RESULT_ROWS + 1,
        }
    ]
    assert client.closed


def test_bigquery_returns_empty_result_with_schema(monkeypatch):
    install_fake_bigquery(monkeypatch)
    result = backends.BigQueryBackend(project="billing-project").query("SELECT 1 AS id")
    assert list(result.columns) == ["id", "label"]
    assert result.empty


def test_bigquery_requires_project_and_positive_billing_limit():
    with pytest.raises(BackendNotConfigured, match="project is not configured"):
        backends.BigQueryBackend().query("SELECT 1")
    with pytest.raises(BackendNotConfigured, match="maximum_bytes_billed"):
        backends.BigQueryBackend(project="billing-project", maximum_bytes_billed=0).query(
            "SELECT 1"
        )
    with pytest.raises(BackendNotConfigured, match="timeout_s"):
        backends.BigQueryBackend(project="billing-project", timeout_s=0).query("SELECT 1")
    with pytest.raises(BackendNotConfigured, match="timeout_s"):
        backends.BigQueryBackend(project="billing-project", timeout_s=10**1000).query("SELECT 1")


def test_bigquery_explains_missing_optional_driver(monkeypatch):
    original_import = __import__

    def import_without_bigquery(name, *args, **kwargs):
        if name == "google.cloud":
            raise ImportError("driver missing")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", import_without_bigquery)
    with pytest.raises(BackendNotConfigured, match="BigQuery support is optional"):
        backends.BigQueryBackend(project="billing-project").query("SELECT 1")


def test_bigquery_enforces_row_and_result_size_limits(monkeypatch):
    install_fake_bigquery(
        monkeypatch,
        rows=[(1, "one"), (2, "two"), (3, "three")],
    )
    monkeypatch.setattr(backends, "MAX_RESULT_ROWS", 2)
    with pytest.raises(QueryResultTooLarge, match="2-row limit"):
        backends.BigQueryBackend(project="billing-project").query("SELECT id, label FROM facts")

    install_fake_bigquery(monkeypatch, rows=[(1, "one")])
    monkeypatch.setattr(backends, "MAX_RESULT_ROWS", 100_000)
    monkeypatch.setattr(backends, "MAX_RESULT_BYTES", 1)
    with pytest.raises(QueryResultTooLarge, match="1-byte limit"):
        backends.BigQueryBackend(project="billing-project").query("SELECT id, label FROM facts")


def test_bigquery_maps_client_timeout_and_closes_client(monkeypatch):
    client, _job = install_fake_bigquery(monkeypatch, error=TimeoutError("deadline"))
    with pytest.raises(QueryTimeout, match="BigQuery query exceeded 60s"):
        backends.BigQueryBackend(project="billing-project").query("SELECT 1")
    assert client.closed


def test_bigquery_backend_is_selected_and_reports_its_dialect(monkeypatch):
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    backend = backends.get_backend(
        config={
            "backend": "bigquery",
            "bigquery": {
                "project": "billing-project",
                "dataset": "analytics",
                "maximum_bytes_billed": 50_000,
                "timeout_s": 4,
            },
        }
    )
    assert isinstance(backend, backends.BigQueryBackend)
    assert backend.maximum_bytes_billed == 50_000
    assert backend.timeout_s == 4
    assert backends.configured_dialect(config={"backend": "bigquery", "bigquery": {}}) == "bigquery"
