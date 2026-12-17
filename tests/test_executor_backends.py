import hashlib
import json

import pandas as pd
import pytest

from spa.errors import BackendNotConfigured, ContractViolation, QueryResultTooLarge, UnsafeSQLError
from spa.retry import with_retry
from spa.sql import backends, executor
from spa.sql.cache import QueryCache
from spa.sql.executor import run_sql
from spa.sql.schema_cache import SchemaCache, schema_drift
from spa.sql_executor import run_sql as compat_run_sql

OK_SQL = "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE"


def test_run_sql_returns_frame_and_uses_cache(graph, tmp_path):
    cache = QueryCache(tmp_path / "q")
    first = run_sql(OK_SQL, graph, cache=cache)
    second = run_sql(OK_SQL, graph, cache=cache)
    assert not first.cached and second.cached
    assert int(first.df["n"][0]) == int(second.df["n"][0]) > 70000


def test_run_sql_does_not_cache_clock_dependent_results(graph, tmp_path):
    class ClockBackend:
        name, dialect = "clock", "duckdb"

        def __init__(self):
            self.calls = 0

        def cache_token(self):
            return "same-snapshot"

        def query(self, sql):
            self.calls += 1
            return pd.DataFrame({"today": [f"run-{self.calls}"]})

    backend = ClockBackend()
    sql = "SELECT CURRENT_DATE AS today FROM contacts c WHERE c.is_test = FALSE LIMIT 1"
    cache = QueryCache(tmp_path / "q")

    first = run_sql(sql, graph, backend=backend, cache=cache)
    second = run_sql(sql, graph, backend=backend, cache=cache)

    assert not first.cached and not second.cached
    assert first.df["today"].tolist() == ["run-1"]
    assert second.df["today"].tolist() == ["run-2"]
    assert backend.calls == 2


def test_backend_without_cache_identity_cannot_reuse_another_source_result(graph, tmp_path):
    class TenantBackend:
        name, dialect = "warehouse", "duckdb"

        def __init__(self, count):
            self.count = count

        def query(self, sql):
            return pd.DataFrame({"n": [self.count]})

    cache = QueryCache(tmp_path / "q")
    first = run_sql(OK_SQL, graph, backend=TenantBackend(1), cache=cache)
    second = run_sql(OK_SQL, graph, backend=TenantBackend(2), cache=cache)

    assert not first.cached and not second.cached
    assert first.df["n"].tolist() == [1]
    assert second.df["n"].tolist() == [2]


def test_result_cache_isolated_by_sql_dialect(graph, tmp_path):
    class DialectBackend:
        name = "warehouse"

        def __init__(self, dialect, value):
            self.dialect = dialect
            self.value = value
            self.calls = 0

        def cache_token(self):
            return "same-snapshot"

        def query(self, sql):
            self.calls += 1
            return pd.DataFrame({"value": [self.value]})

    cache = QueryCache(tmp_path / "q")
    sql = "SELECT 1 / 2 AS value"
    duckdb = DialectBackend("duckdb", 0.5)
    postgres = DialectBackend("postgres", 0)

    duckdb_result = run_sql(sql, graph, backend=duckdb, cache=cache)
    postgres_result = run_sql(sql, graph, backend=postgres, cache=cache)

    assert not duckdb_result.cached
    assert not postgres_result.cached
    assert duckdb_result.df["value"].tolist() == [0.5]
    assert postgres_result.df["value"].tolist() == [0]
    assert duckdb.calls == postgres.calls == 1


def test_disabling_cache_skips_backend_cache_identity(graph, tmp_path):
    class Backend:
        name, dialect = "warehouse", "duckdb"

        def cache_token(self):
            raise AssertionError("cache identity should not be requested")

        def query(self, sql):
            return pd.DataFrame({"n": [1]})

    result = run_sql(
        OK_SQL,
        graph,
        backend=Backend(),
        cache=QueryCache(tmp_path / "q"),
        use_cache=False,
    )

    assert not result.cached
    assert result.df["n"].tolist() == [1]


def test_cache_key_ignores_whitespace_but_not_literal_case(tmp_path):
    sql = "select n from t where c = 'chat'"
    QueryCache(tmp_path, ttl_s=0).put(sql, "duckdb", pd.DataFrame({"a": [1]}))
    assert QueryCache(tmp_path, ttl_s=0).get(sql, "duckdb") is None  # ttl 0: already expired
    live = QueryCache(tmp_path)
    assert live.get("select  n\nfrom t where c = 'chat';", "duckdb")["a"].tolist() == [1]
    assert live.get("select n from t where c = 'Chat'", "duckdb") is None
    assert live.get("select n from t where c = 'chat  x'", "duckdb") is None
    assert live.get(sql, "other-backend") is None
    assert live.clear() == 1


def test_cache_ignores_corrupt_entries(tmp_path):
    cache = QueryCache(tmp_path)
    cache.put("select 1", "duckdb", pd.DataFrame({"a": [1]}))
    next(tmp_path.glob("*.json")).write_text("{not json")
    assert cache.get("select 1", "duckdb") is None


def test_configured_dialect_uses_backend_selection_without_connecting(tmp_path, monkeypatch):
    config_path = tmp_path / "warehouse.yaml"
    config_path.write_text("backend: postgres\npostgres:\n  dsn: ${POSTGRES_DSN}\n")
    monkeypatch.setenv("SPA_WAREHOUSE_CONFIG", str(config_path))
    monkeypatch.delenv("SPA_BACKEND", raising=False)

    assert backends.configured_dialect() == "postgres"

    monkeypatch.setenv("SPA_BACKEND", "bigquery")
    assert backends.configured_dialect() == "bigquery"


def test_configured_dialect_uses_registered_factory_metadata_without_instantiation(monkeypatch):
    class CustomBackend:
        dialect = "postgres"

        def __init__(self, _settings):
            raise AssertionError("dialect lookup must not instantiate the backend")

    monkeypatch.setitem(backends._REGISTERED, "test-custom", CustomBackend)

    assert (
        backends.configured_dialect(
            name="test-custom", config={"backend": "test-custom", "test-custom": {}}
        )
        == "postgres"
    )
    assert (
        backends.configured_dialect(
            name="test-custom",
            config={"backend": "test-custom", "test-custom": {"dialect": "bigquery"}},
        )
        == "bigquery"
    )


def test_registered_backend_requires_a_dialect_for_validation(monkeypatch):
    monkeypatch.setitem(backends._REGISTERED, "test-custom", object())

    with pytest.raises(BackendNotConfigured, match="must expose a `dialect`"):
        backends.configured_dialect(name="test-custom", config={"backend": "test-custom"})


def test_configured_dialect_rejects_unknown_backends_and_dialects(monkeypatch):
    with pytest.raises(BackendNotConfigured, match="Unknown backend"):
        backends.configured_dialect(name="missing", config={"backend": "missing"})

    monkeypatch.setitem(backends._REGISTERED, "test-custom", object())
    with pytest.raises(BackendNotConfigured, match="unsupported SQL dialect"):
        backends.configured_dialect(
            name="test-custom",
            config={"backend": "test-custom", "test-custom": {"dialect": "not-a-dialect"}},
        )


def test_unsafe_and_contract_failures_never_reach_the_backend(graph):
    class Exploding:
        name, dialect = "boom", "duckdb"

        def query(self, sql):
            raise AssertionError("backend must not be called")

    with pytest.raises(UnsafeSQLError):
        run_sql("DELETE FROM contacts", graph, backend=Exploding(), use_cache=False)
    with pytest.raises(ContractViolation):
        run_sql("SELECT * FROM contacts c", graph, backend=Exploding(), use_cache=False)


def test_compat_module_is_the_same_function():
    assert compat_run_sql is run_sql


def test_duckdb_backend_blocks_file_access(spa_env):
    with pytest.raises(Exception, match="(?i)external|disabled|permission"):
        backends.DuckDBBackend().query("SELECT * FROM read_csv('/etc/hosts')")


def test_duckdb_backend_rejects_results_over_row_limit(spa_env):
    backend = backends.DuckDBBackend()

    small = backend.query("SELECT * FROM range(3)")
    assert small["range"].tolist() == [0, 1, 2]

    at_limit = backend.query(f"SELECT * FROM range({backends.MAX_RESULT_ROWS})")
    assert len(at_limit) == backends.MAX_RESULT_ROWS

    with pytest.raises(QueryResultTooLarge, match="100,000-row limit"):
        backend.query("SELECT * FROM range(100001)")


def test_duckdb_backend_rejects_results_over_byte_limit(spa_env, monkeypatch):
    monkeypatch.setattr(backends, "MAX_RESULT_BYTES", 512)

    with pytest.raises(QueryResultTooLarge, match="512-byte limit"):
        backends.DuckDBBackend().query("SELECT repeat('x', 1024) AS payload")


def test_executor_rejects_oversized_cached_and_custom_backend_results(graph, tmp_path):
    oversized = pd.DataFrame({"n": range(backends.MAX_RESULT_ROWS + 1)})
    cache = QueryCache(tmp_path / "q")
    cache.put(OK_SQL, "custom|duckdb|snapshot", oversized)

    class CachedBackend:
        name, dialect = "custom", "duckdb"

        def cache_token(self):
            return "snapshot"

        def query(self, sql):
            raise AssertionError("a cached oversized result must be rejected before querying")

    with pytest.raises(QueryResultTooLarge, match="Cached query result"):
        run_sql(OK_SQL, graph, backend=CachedBackend(), cache=cache)

    class LargeBackend:
        name, dialect = "large", "duckdb"

        def query(self, sql):
            return oversized

    with pytest.raises(QueryResultTooLarge, match="Query result"):
        run_sql(OK_SQL, graph, backend=LargeBackend(), use_cache=False)


def test_executor_rejects_large_text_from_cached_and_custom_backends(graph, tmp_path, monkeypatch):
    monkeypatch.setattr(backends, "MAX_RESULT_BYTES", 128)
    monkeypatch.setattr(executor, "MAX_RESULT_BYTES", 128)
    large_text = pd.DataFrame({"text": ["x" * 200]})
    cache = QueryCache(tmp_path / "large-text-cache")
    cache.put(OK_SQL, "custom|duckdb|snapshot", large_text)

    class CachedBackend:
        name, dialect = "custom", "duckdb"

        def cache_token(self):
            return "snapshot"

        def query(self, sql):
            raise AssertionError("an oversized cached result must be rejected before querying")

    class LargeBackend:
        name, dialect = "large", "duckdb"

        def query(self, sql):
            return large_text

    with pytest.raises(QueryResultTooLarge, match="Cached query result.*128-byte limit"):
        run_sql(OK_SQL, graph, backend=CachedBackend(), cache=cache)
    with pytest.raises(QueryResultTooLarge, match="Query result.*128-byte limit"):
        run_sql(OK_SQL, graph, backend=LargeBackend(), use_cache=False)


def test_missing_demo_db_explains_next_step(tmp_path):
    with pytest.raises(BackendNotConfigured, match="spa data generate"):
        backends.DuckDBBackend(path=tmp_path / "nope.duckdb").query("SELECT 1")


@pytest.mark.parametrize("name", ["databricks", "snowflake", "bigquery", "postgres"])
def test_stub_backends_explain_what_to_implement(name, monkeypatch):
    for var in ("DATABRICKS_TOKEN", "POSTGRES_DSN", "SNOWFLAKE_ACCOUNT", "BIGQUERY_PROJECT"):
        monkeypatch.delenv(var, raising=False)
    from spa.paths import REPO_ROOT

    b = backends.get_backend(
        name, config=backends.load_config(REPO_ROOT / "config" / "warehouse.yaml")
    )
    with pytest.raises(BackendNotConfigured, match="stub"):
        b.query("SELECT 1")
    assert b.missing_settings()


def test_config_placeholders_expand_from_environment(tmp_path, monkeypatch):
    cfg = tmp_path / "w.yaml"
    cfg.write_text("backend: postgres\npostgres:\n  dsn: ${MY_DSN}\n")
    monkeypatch.setenv("MY_DSN", "postgresql://example")
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    conf = backends.load_config(cfg)
    assert conf["postgres"]["dsn"] == "postgresql://example"
    assert backends.get_backend(config=conf).name == "postgres"
    with pytest.raises(BackendNotConfigured, match="Unknown backend"):
        backends.get_backend("oracle", config=conf)


def test_schema_cache_and_drift(graph, tmp_path):
    cache = SchemaCache(root=tmp_path)
    cols = cache.columns("contacts")
    assert "is_test" in cols
    assert len(list(tmp_path.glob("*.json"))) == 1
    drift = schema_drift(graph, cache)
    assert drift["contacts"] == []
    with pytest.raises(ValueError):
        cache.columns("contacts; DROP TABLE x")


def test_schema_cache_bypasses_backends_without_identity(tmp_path):
    class ChangingBackend:
        name, dialect = "warehouse", "duckdb"

        def __init__(self):
            self.calls = 0

        def query(self, sql):
            self.calls += 1
            return pd.DataFrame(columns=[f"column_{self.calls}"])

    backend = ChangingBackend()
    cache = SchemaCache(backend=backend, root=tmp_path)

    assert cache.columns("contacts") == ["column_1"]
    assert cache.columns("contacts") == ["column_2"]
    assert backend.calls == 2
    assert not list(tmp_path.glob("*.json"))


def test_schema_cache_separates_backend_snapshots(tmp_path):
    class SnapshotBackend:
        name, dialect = "warehouse", "duckdb"

        def __init__(self, snapshot):
            self.snapshot = snapshot
            self.calls = 0

        def cache_token(self):
            return self.snapshot

        def query(self, sql):
            self.calls += 1
            return pd.DataFrame(columns=[f"column_{self.snapshot}"])

    first_backend = SnapshotBackend("first")
    second_backend = SnapshotBackend("second")
    first = SchemaCache(backend=first_backend, root=tmp_path)
    second = SchemaCache(backend=second_backend, root=tmp_path)

    assert first.columns("contacts") == ["column_first"]
    assert first.columns("contacts") == ["column_first"]
    assert second.columns("contacts") == ["column_second"]
    assert first_backend.calls == second_backend.calls == 1


def test_schema_drift_redacts_warehouse_exception_details(graph):
    class BrokenCache:
        def columns(self, table, refresh=False):
            raise RuntimeError("connection password=synthetic-private-value")

    issues = schema_drift(graph, BrokenCache())
    message = issues["contacts"][0]
    assert message == "cannot read from warehouse (RuntimeError)"
    assert "synthetic-private-value" not in message


@pytest.mark.parametrize("ttl_s", [-1, float("nan"), float("inf"), float("-inf")])
def test_schema_cache_rejects_invalid_ttl(ttl_s):
    with pytest.raises(ValueError, match="ttl_s must be finite and non-negative"):
        SchemaCache(ttl_s=ttl_s)


def test_retry_retries_transient_errors_only():
    calls = {"n": 0}

    @with_retry(attempts=3, sleep=lambda _: None)
    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("blip")
        return "ok"

    assert flaky() == "ok" and calls["n"] == 3

    @with_retry(attempts=3, sleep=lambda _: None)
    def bad_sql():
        calls["n"] += 1
        raise UnsafeSQLError("no")

    calls["n"] = 0
    with pytest.raises(UnsafeSQLError):
        bad_sql()
    assert calls["n"] == 1


def test_retry_logs_exception_type_without_sensitive_error_text(monkeypatch):
    logged = []
    monkeypatch.setattr("spa.retry.log.warning", lambda *args: logged.append(args))
    secret = "synthetic-private-password"

    @with_retry(attempts=2, sleep=lambda _: None)
    def failing_backend():
        raise ConnectionError(f"warehouse connection failed password={secret}")

    with pytest.raises(ConnectionError):
        failing_backend()

    log_entry = " ".join(map(str, logged[0]))
    assert "ConnectionError" in log_entry
    assert secret not in log_entry


@pytest.mark.parametrize("attempts", [0, -1, True])
def test_retry_rejects_invalid_attempt_count(attempts):
    with pytest.raises(ValueError, match="attempts must be a positive integer"):
        with_retry(attempts=attempts)


@pytest.mark.parametrize(
    "delays",
    [
        (-0.1, 1),
        (0.1, -1),
        (float("nan"), 1),
        (0.1, float("inf")),
        (0.1, float("-inf")),
        ("0.1", 1),
        (True, 1),
    ],
)
def test_retry_rejects_invalid_delays(delays):
    with pytest.raises(ValueError, match="retry delays must be finite and non-negative numbers"):
        with_retry(base_delay_s=delays[0], max_delay_s=delays[1])


def test_tracing_writes_spans_only_when_enabled(graph, spa_env, monkeypatch, tmp_path):
    traces = spa_env / "traces"

    def read_trace_records():
        records = []
        for trace_path in traces.glob("*.jsonl"):
            with trace_path.open() as trace_file:
                records.extend(json.loads(line) for line in trace_file)
        return records

    before = len(read_trace_records())
    monkeypatch.setenv("SPA_TRACE", "1")
    run_sql(OK_SQL, graph, cache=QueryCache(tmp_path))
    lines = read_trace_records()
    assert len(lines) == before + 1
    assert lines[-1]["name"] == "run_sql" and lines[-1]["status"] == "ok"
    assert "rows" in lines[-1] and "df" not in lines[-1]


def test_tracing_records_sql_fingerprint_without_query_literals(
    graph, spa_env, monkeypatch, tmp_path
):
    monkeypatch.setenv("SPA_TRACE", "1")
    sql = "SELECT 'private-marker' AS marker, COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE"
    run_sql(sql, graph, cache=QueryCache(tmp_path))

    traces = spa_env / "traces"
    records = [
        json.loads(line)
        for path in traces.glob("*.jsonl")
        for line in path.read_text().splitlines()
    ]
    record = next(
        item
        for item in records
        if item.get("sql_sha256") == hashlib.sha256(sql.encode()).hexdigest()
    )
    assert "sql" not in record
    assert "private-marker" not in json.dumps(record)


def test_cached_result_matches_a_fresh_query(graph, tmp_path):
    sql = (
        "SELECT c.contact_date, DATE_TRUNC('week', c.contact_date) AS wk, c.channel, "
        "c.handle_seconds, c.resolved_first_contact, c.handle_seconds / 60.0 AS m, "
        "NULL::INT AS missing FROM contacts c WHERE c.is_test = FALSE ORDER BY c.contact_id "
        "LIMIT 50"
    )
    cache = QueryCache(tmp_path)
    fresh = run_sql(sql, graph, cache=cache).df
    cached = run_sql(sql, graph, cache=cache)
    assert cached.cached
    pd.testing.assert_frame_equal(cached.df, fresh, check_exact=False, rtol=1e-12)


def test_cache_skips_frames_it_cannot_store_and_old_formats(tmp_path):
    cache = QueryCache(tmp_path)
    dup = pd.DataFrame([[1, 2]], columns=["a", "a"])
    cache.put("select 1 a, 2 a", "duckdb", dup)
    assert cache.get("select 1 a, 2 a", "duckdb") is None
    cache.put("select 1", "duckdb", pd.DataFrame({"a": [1]}))
    path = next(tmp_path.glob("*.json"))
    path.write_text(json.dumps({"columns": ["a"], "data": [[1]]}))  # pre-v1 format
    assert cache.get("select 1", "duckdb") is None


def test_commented_out_code_does_not_share_a_cache_entry(graph, tmp_path):
    cache = QueryCache(tmp_path)
    live = "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE\nAND c.channel = 'chat'"
    commented = (
        "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE -- x\nAND c.channel = 'chat'"
    )
    one_line = (
        "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE -- x AND c.channel = 'chat'"
    )
    a = run_sql(live, graph, cache=cache).df["n"][0]
    b = run_sql(commented, graph, cache=cache).df["n"][0]
    c = run_sql(one_line, graph, cache=cache).df["n"][0]
    assert a == b and c > a


def test_regenerated_data_is_never_served_from_cache(tmp_path, graph):
    from spa.data.generate import Config, write_warehouse

    db = tmp_path / "w.duckdb"
    small = dict(n_customers=200, n_agents=10, base_daily_contacts=5)
    write_warehouse(db, Config(seed=1, **small))
    cache = QueryCache(tmp_path / "c")
    backend = backends.DuckDBBackend(path=db)
    first = run_sql(OK_SQL, graph, backend=backend, cache=cache).df["n"][0]
    write_warehouse(db, Config(seed=2, **small))
    second = run_sql(OK_SQL, graph, backend=backend, cache=cache)
    assert not second.cached and second.df["n"][0] != first


def test_registered_backends_take_precedence(tmp_path):
    class Fake:
        name, dialect = "fake", "duckdb"

        def __init__(self, settings):
            self.settings = settings

        def query(self, sql):
            return pd.DataFrame({"x": [1]})

    backends.register_backend("fake", Fake)
    b = backends.get_backend("fake", config={"fake": {"dsn": "x"}})
    assert isinstance(b, Fake) and b.settings == {"dsn": "x"}
