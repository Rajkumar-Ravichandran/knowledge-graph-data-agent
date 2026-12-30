import pytest

from spa.errors import ResolutionError
from spa.sql.builder import build_metric_sql, join_path
from spa.sql.contract import check_contract


def test_missing_mandatory_filter_is_an_error(graph):
    res = check_contract("SELECT COUNT(*) FROM contacts c", graph)
    assert not res.ok
    assert "c.is_test = FALSE" in res.errors[0]


def test_query_analysis_error_does_not_echo_exception_contents(graph, monkeypatch):
    import spa.sql.contract as contract

    secret = "sk-proj-" + "TESTKEYTESTKEYTESTKEY"
    monkeypatch.setattr(
        contract,
        "traverse_scope",
        lambda _tree: (_ for _ in ()).throw(ValueError(secret)),
    )

    result = contract.check_contract(
        "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE", graph
    )

    assert not result.ok
    assert secret not in " ".join(result.errors)
    assert "ValueError" in result.errors[0]


def test_filter_in_join_condition_counts(graph):
    sql = (
        "SELECT COUNT(*) FROM agents a JOIN contacts c "
        "ON c.agent_id = a.agent_id AND c.is_test = FALSE"
    )
    assert check_contract(sql, graph).ok


def test_filter_inside_cte_counts(graph):
    sql = "WITH x AS (SELECT * FROM contacts c WHERE c.is_test = FALSE) SELECT COUNT(*) FROM x"
    res = check_contract(sql, graph)
    assert res.ok and res.tables == ["contacts"]


FILTER_HOLDS = [
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c WHERE FALSE = c.is_test AND c.channel = 'chat'",
    "SELECT COUNT(*) FROM contacts WHERE is_test = FALSE",
    "SELECT COUNT(*) FROM contacts AS x WHERE (x.is_test = false)",
    "SELECT COUNT(*) FROM agents a JOIN contacts c ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "SELECT 1 FROM contacts c WHERE c.is_test = FALSE "
    "UNION ALL SELECT 1 FROM contacts d WHERE d.is_test = FALSE",
    "SELECT * FROM range(3)",
    # date spine: the filter belongs in the LEFT JOIN's ON for the joined (null-padded) table
    "SELECT d.d, COUNT(c.contact_id) FROM generate_series(DATE '2025-01-01', DATE '2025-01-05', "
    "INTERVAL 1 DAY) AS d(d) LEFT JOIN contacts c ON c.contact_date = d.d AND c.is_test = FALSE "
    "GROUP BY 1",
    "SELECT * FROM agents a LEFT JOIN contacts c ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c RIGHT JOIN agents a "
    "ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c JOIN agents a ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c, unnest([1]) AS u(x) WHERE c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c, LATERAL (SELECT c.handle_seconds * 2 AS h) x "
    "WHERE c.is_test = FALSE",
    # equivalent boolean forms and identifier case
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test IS FALSE",
    "SELECT COUNT(*) FROM contacts c WHERE NOT c.is_test",
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test <> TRUE",
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE::BOOLEAN",
    'SELECT COUNT(*) FROM contacts "C" WHERE "C"."IS_TEST" = FALSE',
    'SELECT COUNT(*) FROM contacts "Ж" WHERE "Ж".is_test = FALSE',
    "SELECT COUNT(*) FROM contacts c JOIN agents a ON c.agent_id = a.agent_id "
    "WHERE is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test IS NOT DISTINCT FROM FALSE",
    "SELECT COUNT(*) FROM main.contacts c WHERE c.is_test = FALSE",
    "SELECT COUNT(*) FROM main.contacts WHERE is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test IN (FALSE)",
    "SELECT COUNT(*) FROM agents a, contacts c RIGHT JOIN surveys s "
    "ON s.contact_id = c.contact_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM agents a ANTI JOIN contacts c "
    "ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM agents a SEMI JOIN contacts c "
    "ON c.agent_id = a.agent_id AND c.is_test = FALSE",
]
FILTER_BYPASSES = [
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE OR TRUE",
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test = TRUE",
    "SELECT COUNT(*) FROM contacts c WHERE c.is_test IS NOT NULL",
    "SELECT COUNT(*) FROM contacts c WHERE NOT (c.is_test = FALSE)",
    "SELECT COUNT(*) FROM contacts c WHERE CASE WHEN c.is_test THEN TRUE ELSE TRUE END",
    "SELECT 1 FROM contacts c WHERE c.is_test = FALSE UNION ALL SELECT 1 FROM contacts c",
    # the filter in an outer join's ON does not remove rows of the preserved side
    "SELECT COUNT(*) FROM contacts c LEFT JOIN agents a "
    "ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM agents a RIGHT JOIN contacts c "
    "ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c FULL JOIN agents a "
    "ON c.agent_id = a.agent_id AND c.is_test = FALSE",
    "WITH contacts AS (SELECT * FROM contacts) SELECT COUNT(*) FROM contacts",
    "SELECT * FROM contacts WHERE contact_id NOT IN "
    "(SELECT contact_id FROM contacts c WHERE c.is_test = FALSE)",
    "SELECT * FROM contacts c JOIN (SELECT 1 AS is_test) x ON x.is_test = FALSE",
    "SELECT * FROM contacts c, agents a WHERE a.is_test = FALSE",
    "SELECT * FROM read_json_objects_auto('/tmp/x.json')",
    "SELECT * FROM duckdb_settings()",
    "SELECT * FROM '/etc/passwd'",
    # round 7: casts that turn both TRUE and FALSE into NULL, compared null-safely
    "SELECT COUNT(*) FROM contacts c WHERE TRY_CAST(c.is_test::VARCHAR AS INT) "
    "IS NOT DISTINCT FROM TRY_CAST(FALSE::VARCHAR AS INT)",
    "SELECT COUNT(*) FROM contacts c WHERE TRY_CAST(c.is_test::VARCHAR AS DATE) "
    "IS NOT DISTINCT FROM TRY_CAST(FALSE::VARCHAR AS DATE)",
    "SELECT COUNT(*) FROM contacts c WHERE CAST(c.is_test AS INT) = CAST(FALSE AS INT)",
    # round 6: DuckDB folds only ASCII case, so "Ж" and "ж" are different aliases
    'SELECT COUNT(*) FROM contacts "Ж", (SELECT FALSE AS is_test) "ж" WHERE "ж".is_test = FALSE',
    'SELECT COUNT(*) FROM contacts "Σ" JOIN (SELECT FALSE AS is_test) "σ" ON "σ".is_test = FALSE',
    # round 5: quoted identifiers containing a dot are not qualified columns
    'SELECT COUNT(*) FROM contacts c, (SELECT FALSE AS "c.is_test") d WHERE "c.is_test" = FALSE',
    'SELECT COUNT(*) FROM contacts WHERE "contacts.is_test" = FALSE',
    'SELECT COUNT(*) FROM contacts c JOIN (SELECT FALSE AS "c.is_test") d ON "c.is_test" = FALSE',
    'SELECT COUNT(*) FROM contacts c, unnest([FALSE]) AS u("c.is_test") WHERE "c.is_test" = FALSE',
    "SELECT COUNT(*) FROM contacts AS \"c.x\", (SELECT {'is_test': FALSE} AS x) AS c "
    "WHERE c.x.is_test = FALSE",
    # round 4: a comma binds more loosely than JOIN
    "SELECT COUNT(*) FROM contacts c, agents a RIGHT JOIN (SELECT 1 AS one) o "
    "ON c.is_test = FALSE AND c.agent_id = a.agent_id",
    "SELECT COUNT(*) FROM contacts c, agents a RIGHT JOIN surveys s "
    "ON c.is_test = FALSE AND c.agent_id = a.agent_id",
    "SELECT COUNT(*) FROM contacts c JOIN agents a ON TRUE, surveys s RIGHT JOIN agents b "
    "ON c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c, agents a JOIN surveys s "
    "ON s.contact_id = c.contact_id AND c.is_test = FALSE",
    # round 3: an anti join keeps the earlier rows that FAIL its ON
    "SELECT COUNT(*) FROM contacts c ANTI JOIN surveys s ON c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c ANTI JOIN surveys s "
    "ON s.contact_id = c.contact_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM contacts c ASOF JOIN surveys s "
    "ON s.contact_id = c.contact_id AND c.is_test = FALSE",
    "SELECT COUNT(*) FROM main.contacts",
    # round 2: renamed alias columns, statements the scope analysis cannot see into
    "SELECT COUNT(*) FROM contacts c(contact_id, customer_id, agent_id, contact_date, channel, "
    "topic, handle_seconds, resolved_first_contact, is_test, transferred) WHERE c.is_test = FALSE",
    "SELECT * FROM (SUMMARIZE contacts)",
    "SELECT * FROM (PIVOT contacts ON is_test USING COUNT(*))",
    "SELECT * FROM (UNPIVOT contacts ON channel, topic INTO NAME k VALUE v)",
    "SELECT * FROM contacts c PIVOT (COUNT(*) FOR channel IN ('chat')) WHERE c.is_test = FALSE",
]


@pytest.mark.parametrize("sql", FILTER_HOLDS)
def test_mandatory_filter_accepted_in_every_valid_shape(graph, sql):
    res = check_contract(sql, graph)
    assert res.ok, res.errors


@pytest.mark.parametrize("sql", FILTER_BYPASSES)
def test_mandatory_filter_bypasses_are_blocked(graph, sql):
    from spa.errors import UnsafeSQLError

    try:
        assert not check_contract(sql, graph).ok
    except UnsafeSQLError:
        pass  # rejected even earlier, by the guard


def test_literal_case_matters_in_mandatory_filters(graph):
    import copy

    g = copy.copy(graph)
    g.nodes = dict(graph.nodes)
    node = copy.copy(graph.nodes["contacts"])
    node.meta = {
        **node.meta,
        "mandatory_filters": [{"column": "channel", "sql": "c.channel = 'PHONE'"}],
    }
    g.nodes["contacts"] = node
    assert check_contract("SELECT 1 FROM contacts c WHERE c.channel = 'PHONE'", g).ok
    assert not check_contract("SELECT 1 FROM contacts c WHERE c.channel = 'phone'", g).ok


def test_unknown_table_is_an_error_unless_allowed(graph):
    assert not check_contract("SELECT * FROM secret_table", graph).ok
    res = check_contract("SELECT * FROM secret_table", graph, allow_unknown_tables=True)
    assert res.ok and res.warnings


def test_wrong_case_literal_warns_with_suggestion(graph):
    res = check_contract(
        "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE AND c.channel IN ('Chat')", graph
    )
    assert res.ok
    assert any("Did you mean 'chat'" in w for w in res.warnings)


@pytest.mark.parametrize(
    ("expression", "resolved_value"),
    [
        ("CAST('chta' AS VARCHAR)", "chta"),
        ("TRY_CAST('chta' AS VARCHAR)", "chta"),
        ("LOWER('CHTA')", "chta"),
        ("UPPER('chta')", "CHTA"),
    ],
)
def test_unknown_string_values_inside_common_expressions_warn(graph, expression, resolved_value):
    res = check_contract(
        f"SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE AND c.channel = {expression}",
        graph,
    )

    assert res.ok
    assert any(
        f"'{resolved_value}' is not a known value of channel" in warning for warning in res.warnings
    )


@pytest.mark.parametrize(
    "expression",
    ["CAST('chat' AS VARCHAR)", "TRY_CAST('chat' AS VARCHAR)", "LOWER('CHAT')"],
)
def test_known_string_values_inside_common_expressions_pass(graph, expression):
    res = check_contract(
        f"SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE AND c.channel = {expression}",
        graph,
    )

    assert res.ok
    assert not any("is not a known value of channel" in warning for warning in res.warnings)


def test_in_list_checks_string_expressions(graph):
    res = check_contract(
        "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE "
        "AND c.channel IN (CAST('chta' AS VARCHAR), LOWER('CHAT'))",
        graph,
    )

    assert res.ok
    assert sum("is not a known value of channel" in warning for warning in res.warnings) == 1
    assert any("'chta' is not a known value of channel" in warning for warning in res.warnings)


def test_unsupported_string_expression_is_reported_as_unchecked(graph):
    res = check_contract(
        "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE "
        "AND c.channel = COALESCE('chta', 'chat')",
        graph,
    )

    assert res.ok
    assert any(
        "A string expression for channel could not be checked against its known values" in warning
        for warning in res.warnings
    )


def test_unsupported_string_expression_in_in_list_is_reported_as_unchecked(graph):
    res = check_contract(
        "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE "
        "AND c.channel IN (COALESCE('chta', 'chat'))",
        graph,
    )

    assert res.ok
    assert any(
        "A string expression for channel could not be checked against its known values" in warning
        for warning in res.warnings
    )


@pytest.mark.parametrize("dialect", ["duckdb", "postgres", "bigquery", "snowflake"])
def test_string_cast_literals_are_checked_across_warehouse_dialects(graph, dialect):
    res = check_contract(
        "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE "
        "AND c.channel = CAST('chta' AS VARCHAR)",
        graph,
        dialect=dialect,
    )

    assert res.ok
    assert any("'chta' is not a known value of channel" in warning for warning in res.warnings)


@pytest.mark.parametrize("dialect", ["postgres", "bigquery", "snowflake"])
def test_fixed_width_char_cast_is_explicitly_unchecked(graph, dialect):
    res = check_contract(
        "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE "
        "AND c.channel = CAST('chta' AS CHAR)",
        graph,
        dialect=dialect,
    )

    assert res.ok
    assert any(
        "A string expression for channel could not be checked against its known values" in warning
        for warning in res.warnings
    )


def test_misspelled_column_warns_with_suggestion(graph):
    res = check_contract("SELECT c.topik FROM contacts c WHERE c.is_test = FALSE", graph)
    assert any(
        "Column `c.topik` is not documented on contacts. Did you mean `c.topic`?" in w
        for w in res.warnings
    )


def _case_sensitive_graph(graph):
    import copy

    g = copy.copy(graph)
    g.nodes = dict(graph.nodes)
    node = copy.copy(graph.nodes["contacts"])
    node.meta = {
        **node.meta,
        "full_name": "CaseSensitiveContacts",
        "alias": "c",
        "columns": {"ContactID": "Contact identifier.", "Is_Test": "QA rows."},
        "mandatory_filters": [{"column": "Is_Test", "sql": 'c."Is_Test" = FALSE'}],
        "known_literals": {},
    }
    g.nodes["contacts"] = node
    return g


def test_quoted_identifier_case_can_be_checked_strictly(graph):
    g = _case_sensitive_graph(graph)
    sql = 'SELECT "c"."ContactID" FROM "CaseSensitiveContacts" AS "c" WHERE "c"."Is_Test" = FALSE'

    result = check_contract(sql, g, "postgres", case_sensitive_quoted_identifiers=True)

    assert result.ok, result.errors


def test_strict_quoted_identifiers_reject_wrong_case_table_and_filter(graph):
    g = _case_sensitive_graph(graph)
    wrong_table = (
        'SELECT "c"."ContactID" FROM "casesensitivecontacts" AS "c" WHERE "c"."Is_Test" = FALSE'
    )
    wrong_filter = (
        'SELECT "c"."ContactID" FROM "CaseSensitiveContacts" AS "c" WHERE "c"."is_test" = FALSE'
    )
    wrong_alias = (
        'SELECT "c"."ContactID" FROM "CaseSensitiveContacts" AS "c" WHERE "C"."Is_Test" = FALSE'
    )

    table_result = check_contract(wrong_table, g, case_sensitive_quoted_identifiers=True)
    filter_result = check_contract(wrong_filter, g, case_sensitive_quoted_identifiers=True)
    alias_result = check_contract(wrong_alias, g, case_sensitive_quoted_identifiers=True)

    assert not table_result.ok and "not documented" in table_result.errors[0]
    assert not filter_result.ok and "Missing mandatory filter" in filter_result.errors[0]
    assert not alias_result.ok and "Missing mandatory filter" in alias_result.errors[0]


def test_strict_quoted_identifier_mode_keeps_unquoted_table_folding(graph):
    g = _case_sensitive_graph(graph)
    sql = 'SELECT c."ContactID" FROM casesensitivecontacts c WHERE c."Is_Test" = FALSE'

    result = check_contract(sql, g, case_sensitive_quoted_identifiers=True)

    assert result.ok, result.errors


def test_strict_mode_rejects_ambiguous_unquoted_table_names(graph):
    import copy

    g = _case_sensitive_graph(graph)
    collision = copy.copy(graph.nodes["agents"])
    collision.meta = {**collision.meta, "full_name": "casesensitivecontacts"}
    g.nodes["agents"] = collision
    sql = 'SELECT c."ContactID" FROM casesensitivecontacts c WHERE c."Is_Test" = FALSE'

    result = check_contract(sql, g, case_sensitive_quoted_identifiers=True)

    assert not result.ok
    assert "Table casesensitivecontacts is not documented" in result.errors[0]


def test_default_quoted_identifier_mode_remains_case_insensitive(graph):
    g = _case_sensitive_graph(graph)
    sql = 'SELECT "C"."CONTACTID" FROM "casesensitivecontacts" AS "C" WHERE "C"."IS_TEST" = FALSE'

    result = check_contract(sql, g)

    assert result.ok, result.errors


def test_strict_quoted_identifier_mode_accepts_default_schema_qualification(graph):
    g = _case_sensitive_graph(graph)
    sql = (
        'SELECT "c"."ContactID" FROM main."CaseSensitiveContacts" AS "c" '
        'WHERE "c"."Is_Test" = FALSE'
    )

    result = check_contract(sql, g, case_sensitive_quoted_identifiers=True)

    assert result.ok, result.errors


def test_strict_quoted_cte_names_use_exact_case(graph):
    g = _case_sensitive_graph(graph)
    colliding = (
        'WITH "CaseSensitiveContacts" AS (SELECT 1 AS value) '
        'SELECT value FROM "CaseSensitiveContacts"'
    )
    distinct = (
        'WITH "casesensitivecontacts" AS (SELECT 1 AS value) '
        'SELECT value FROM "casesensitivecontacts"'
    )

    collision_result = check_contract(colliding, g, case_sensitive_quoted_identifiers=True)
    distinct_result = check_contract(distinct, g, case_sensitive_quoted_identifiers=True)

    assert not collision_result.ok and "CTE" in collision_result.errors[0]
    assert distinct_result.ok, distinct_result.errors


def test_strict_quoted_column_case_mismatch_warns(graph):
    g = _case_sensitive_graph(graph)
    sql = 'SELECT "c"."contactid" FROM "CaseSensitiveContacts" AS "c" WHERE "c"."Is_Test" = FALSE'

    result = check_contract(sql, g, case_sensitive_quoted_identifiers=True)

    assert result.ok
    assert any(
        "Column `c.contactid` is not documented on contacts. Did you mean `c.ContactID`?" in warning
        for warning in result.warnings
    )


def test_builder_output_always_passes_the_contract(graph):
    for m in (n.id for n in graph.of_type("metric")):
        sql = build_metric_sql(graph, m, "2025-01-01", "2025-01-31", by=["channel"], grain="week")
        res = check_contract(sql, graph)
        assert res.ok, (m, res.errors)


def test_every_live_metric_builds_sql_that_passes_the_contract(live_graph):
    """Metrics contributors add (in any domain) must produce contract-clean SQL."""
    for m in live_graph.of_type("metric"):
        sql = build_metric_sql(live_graph, m.id, "2025-01-01", "2025-01-31", grain="week")
        res = check_contract(sql, live_graph)
        assert res.ok, (m.id, res.errors)


def test_builder_joins_through_intermediate_table(graph):
    sql = build_metric_sql(graph, "csat_rate", "2025-10-01", "2025-12-31", segment="enterprise")
    assert "JOIN contacts c" in sql and "JOIN customers cu" in sql
    assert "c.is_test = FALSE" in sql and "cu.plan_tier = 'enterprise'" in sql


def test_builder_filters_validate_values_and_escape(graph):
    sql = build_metric_sql(
        graph, "fcr_rate", "2025-08-01", "2025-08-31", filters={"vendor": "partner_b"}
    )
    assert "a.vendor = 'partner_b'" in sql
    with pytest.raises(ResolutionError, match="not a value"):
        build_metric_sql(
            graph, "fcr_rate", "2025-08-01", "2025-08-31", filters={"vendor": "x' OR '1'='1"}
        )


def test_builder_rejects_unknown_grain_and_metric(graph):
    with pytest.raises(ResolutionError):
        build_metric_sql(graph, "fcr_rate", "2025-01-01", "2025-01-31", grain="fortnight")
    with pytest.raises(KeyError):
        build_metric_sql(graph, "not_a_metric", "2025-01-01", "2025-01-31")


def test_join_path_to_self_is_empty(graph):
    assert join_path(graph, "contacts", {"contacts"}) == []


@pytest.mark.parametrize("bad", ["2025-13-01", "2025-01-01' OR TRUE OR DATE '2025-01-01", "soon"])
def test_builder_rejects_non_dates(graph, bad):
    with pytest.raises(ResolutionError, match="YYYY-MM-DD"):
        build_metric_sql(graph, "fcr_rate", bad, "2025-01-31")


def test_builder_rejects_reversed_window(graph):
    with pytest.raises(ResolutionError, match="after"):
        build_metric_sql(graph, "fcr_rate", "2025-02-01", "2025-01-31")


def test_builder_parenthesises_terms_containing_or(graph):
    from spa.sql.builder import _as_conjunct

    assert _as_conjunct("c.is_test = FALSE") == "c.is_test = FALSE"
    assert _as_conjunct("(a = 1 OR b = 2)") == "(a = 1 OR b = 2)"
    assert _as_conjunct("(a = 1) OR b = 2") == "((a = 1) OR b = 2)"
    assert _as_conjunct("a = 1\nOR b = 2") == "(a = 1\nOR b = 2)"


def test_grain_clips_to_complete_periods_by_default(graph):
    notes: list[str] = []
    sql = build_metric_sql(graph, "fcr_rate", "2025-10-01", "2025-10-31", grain="week", notes=notes)
    assert "c.contact_date >= DATE '2025-10-05'" in sql  # Sunday
    assert "c.contact_date < DATE '2025-10-26'" in sql  # day after Saturday 2025-10-25
    assert notes and "clipped" in notes[0]
    whole = build_metric_sql(graph, "fcr_rate", "2025-01-01", "2025-03-31", grain="month")
    assert "DATE '2025-01-01'" in whole and "DATE '2025-04-01'" in whole
    with pytest.raises(ResolutionError, match="no complete week"):
        build_metric_sql(graph, "fcr_rate", "2025-10-01", "2025-10-04", grain="week")


def test_partial_periods_are_flagged_with_days_in_period(graph, spa_env):
    import duckdb

    notes: list[str] = []
    sql = build_metric_sql(
        graph,
        "contact_volume",
        "2025-10-01",
        "2025-10-31",
        grain="week",
        partial_periods=True,
        notes=notes,
    )
    assert check_contract(sql, graph).ok
    assert notes and "partial" in notes[0]
    db = spa_env / "demo" / "acme.duckdb"
    df = duckdb.connect(str(db), read_only=True).execute(sql).fetchdf()
    days = dict(zip(df["period"].dt.strftime("%Y-%m-%d"), df["days_in_period"], strict=True))
    assert days == {
        "2025-09-28": 4,
        "2025-10-05": 7,
        "2025-10-12": 7,
        "2025-10-19": 7,
        "2025-10-26": 6,
    }


def test_window_bounds_keep_the_whole_last_day_of_a_timestamp_column(graph):
    """`BETWEEN DATE 'x' AND DATE 'y'` drops everything after midnight on y for TIMESTAMPs."""
    import duckdb

    sql = build_metric_sql(graph, "contact_volume", "2025-01-01", "2025-01-02")
    assert "BETWEEN" not in sql
    where = sql.split("WHERE", 1)[1].split("GROUP BY")[0]
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE contacts AS SELECT TIMESTAMP '2025-01-02 15:00:00' AS contact_date, "
        "FALSE AS is_test"
    )
    hit = con.execute(f"SELECT COUNT(*) FROM contacts c WHERE {where}").fetchone()[0]
    assert hit == 1
