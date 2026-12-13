import pytest

from spa.errors import UnsafeSQLError
from spa.sql.guard import check_read_only

ALLOWED = [
    "SELECT 1",
    "SELECT update_date AS drop FROM t",
    "WITH x AS (SELECT 1 AS a) SELECT a FROM x",
    "SELECT a FROM t UNION ALL SELECT a FROM u",
    "SELECT 1;",
    "SELECT 'DELETE FROM t' AS s",
]
BLOCKED = [
    ("DELETE FROM contacts", "DELETE"),
    ("UPDATE t SET a = 1", "UPDATE"),
    ("INSERT INTO t VALUES (1)", "INSERT"),
    ("DROP TABLE t", "DROP"),
    ("CREATE TABLE x AS SELECT 1", "CREATE"),
    ("ALTER TABLE t ADD COLUMN c INT", "ALTER"),
    ("SELECT 1; DROP TABLE t", "Exactly one"),
    ("SELECT * FROM read_csv('/etc/passwd')", "read_csv"),
    ("SELECT * FROM read_parquet('x.parquet')", "read_parquet"),
    ("SELECT * FROM glob('*')", "glob"),
    ("SELECT getenv('HOME')", "getenv"),
    ("SELECT http_get('https://example.test')", "http_get"),
    ("SELECT http_post('https://example.test', 'payload')", "http_post"),
    ("SELECT http_head('https://example.test')", "http_head"),
    ("SELECT http_put('https://example.test', 'payload')", "http_put"),
    ("SELECT http_patch('https://example.test', 'payload')", "http_patch"),
    ("SELECT http_delete('https://example.test')", "http_delete"),
    ("SELECT http_post_form('https://example.test', 'form-data')", "http_post_form"),
    ("SELECT http_post_multipart('https://example.test', 'payload')", "http_post_multipart"),
    ("ATTACH 'x.db' AS x", "SELECT"),
    ("COPY t TO 'out.csv'", "SELECT"),
    ("PRAGMA database_list", "SELECT"),
    ("SELECT * INTO new_t FROM t", "INTO"),
    ("", "Exactly one"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_read_only_queries_pass(sql):
    assert check_read_only(sql) is not None


@pytest.mark.parametrize(("sql", "why"), BLOCKED)
def test_writes_files_and_multi_statements_are_blocked(sql, why):
    with pytest.raises(UnsafeSQLError, match=why):
        check_read_only(sql)


def test_unparseable_sql_is_reported_not_raised_raw():
    secret = "sk-proj-" + "TESTKEYTESTKEYTESTKEY"
    with pytest.raises(UnsafeSQLError, match="parse|one"):
        check_read_only(f"SELECT '{secret}' FROM WHERE (")

    with pytest.raises(UnsafeSQLError) as error:
        check_read_only(f"SELECT '{secret}' FROM WHERE (")
    assert secret not in str(error.value)
    assert "ParseError" in str(error.value)
    assert error.value.__suppress_context__


@pytest.mark.parametrize(
    ("sql", "dialect"),
    [
        ("SELECT pg_read_file('/etc/passwd')", "postgres"),
        ("SELECT lo_unlink(123)", "postgres"),
        ("SELECT lo_create(123)", "postgres"),
        ("SELECT lo_creat(-1)", "postgres"),
        ("SELECT lo_from_bytea(0, '\\x00')", "postgres"),
        ("SELECT lo_put(123, 0, '\\x00')", "postgres"),
        ("SELECT lowrite(1, '\\x00')", "postgres"),
        ("SELECT lo_truncate(1, 0)", "postgres"),
        ("SELECT * FROM dblink('host=x', 'select 1') AS t(a int)", "postgres"),
        ("SELECT set_config('search_path', 'x', false)", "postgres"),
        ("SELECT pg_advisory_lock(42)", "postgres"),
        ("SELECT pg_advisory_xact_lock(42)", "postgres"),
        ("SELECT pg_try_advisory_lock_shared(42)", "postgres"),
        ("SELECT reflect('java.lang.Runtime', 'getRuntime')", "databricks"),
        ("SELECT * FROM t FOR UPDATE", "postgres"),
    ],
)
def test_dialect_specific_dangers_are_blocked(sql, dialect):
    with pytest.raises(UnsafeSQLError):
        check_read_only(sql, dialect)


def test_deeply_nested_sql_is_rejected_not_crashing():
    sql = "SELECT " + "(" * 400 + "1" + ")" * 400 + " AS x"
    with pytest.raises(UnsafeSQLError):
        check_read_only(sql)


def test_tokenizer_errors_become_unsafe_sql_errors():
    with pytest.raises(UnsafeSQLError):
        check_read_only("SELECT 1 /* /* */")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM 'secrets.csv'",
        "SELECT * FROM 'data'",
        'SELECT * FROM "x.csv"',
        "WITH a AS (SELECT * FROM 'x.json') SELECT * FROM a",
        "SELECT * FROM (SELECT * FROM 'x.parquet') AS s",
        "SELECT * FROM t WHERE id IN (SELECT id FROM 'https://example.com/x.csv')",
        "SELECT * FROM read_json_objects('x.json')",
        "SELECT * FROM read_xlsx('x.xlsx')",
        "SELECT * FROM sqlite_scan('x.db', 't')",
        "SELECT * FROM delta_scan('s3://b/t')",
        "SELECT * FROM iceberg_scan('s3://b/t')",
        "SELECT * FROM parquet_metadata('x.parquet')",
        "SELECT * FROM duckdb_secrets()",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM some_future_reader('x')",
        "SELECT getvariable('token')",
        "SELECT (SELECT value FROM duckdb_settings() LIMIT 1) AS v",
    ],
)
def test_string_literal_tables_and_unlisted_table_functions_are_blocked(sql):
    with pytest.raises(UnsafeSQLError):
        check_read_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM range(3)",
        "SELECT * FROM generate_series(1, 3)",
        "SELECT * FROM unnest([1, 2])",
        'SELECT * FROM "contacts" AS c',
        "SELECT * FROM main.contacts",
    ],
)
def test_row_generators_and_plain_tables_still_pass(sql):
    assert check_read_only(sql) is not None


@pytest.mark.parametrize(
    "predicate",
    [
        "is_test = FALSE; COPY (SELECT 1) TO '/tmp/x'",
        "TRUE UNION SELECT 1 FROM t",
        "id IN (SELECT id FROM other)",
        "TRUE GROUP BY 1",
        "read_text('/etc/passwd') IS NOT NULL",
    ],
)
def test_filter_sql_accepts_only_one_plain_predicate(predicate):
    from spa.sql.guard import check_filter_sql

    with pytest.raises(UnsafeSQLError):
        check_filter_sql(predicate)
    assert check_filter_sql("c.is_test = FALSE AND channel <> 'x'") is not None


def test_identifier_helpers():
    from spa.sql.guard import is_qualified_name, quote_identifier

    assert is_qualified_name("contacts") and is_qualified_name("cat.sch.contacts")
    for bad in ("contacts; DROP", "a.b.c.d", "x.csv/..", "", "a b", "'x'"):
        assert not is_qualified_name(bad)
    assert quote_identifier("main.contacts") == '"main"."contacts"'
    with pytest.raises(UnsafeSQLError):
        quote_identifier('a"b')


def test_duckdb_connections_are_locked_down(tmp_path):
    import duckdb

    from spa.sql.duckdb_safe import connect_readonly

    db = tmp_path / "w.duckdb"
    duckdb.connect(str(db)).close()
    con = connect_readonly(db)
    try:
        for sql in (
            f"COPY (SELECT 1) TO '{tmp_path / 'out.csv'}'",
            "SET enable_external_access = true",
            "SET autoload_known_extensions = true",
            "INSTALL httpfs",
        ):
            with pytest.raises(duckdb.Error):
                con.execute(sql)
    finally:
        con.close()
    assert not (tmp_path / "out.csv").exists()
