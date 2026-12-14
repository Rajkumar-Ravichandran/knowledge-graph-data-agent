"""spa.kg.freshness and the scripts built on it: check_freshness, mark_stale_findings,
update_index_counts, enrich_kg_nodes."""

from __future__ import annotations

import datetime as dt
import os
import time

import duckdb
import pytest
from test_tools_kgfixture import TODAY, load_script, make_kg

from spa.kg import freshness as fr
from spa.kg.loader import load_graph


@pytest.fixture()
def kg(tmp_path):
    return make_kg(tmp_path / "kg")


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "w.duckdb"
    con = duckdb.connect(str(path))
    con.execute(
        "CREATE TABLE tickets (ticket_id INT, opened_on DATE, channel VARCHAR, resolved BOOLEAN,"
        " is_test BOOLEAN, team_id INT, priority INT)"
    )
    con.execute(
        "INSERT INTO tickets VALUES (1, DATE '2026-01-09', 'phone', TRUE, FALSE, 1, 1),"
        " (2, DATE '2026-01-08', 'email', FALSE, FALSE, 1, 2),"
        " (3, DATE '2026-01-10', 'chat', TRUE, TRUE, 1, 1)"
    )
    con.execute("CREATE TABLE teams (team_id INT, created_on DATE)")
    con.execute("INSERT INTO teams VALUES (1, DATE '2025-01-01')")
    con.close()
    return path


def test_as_date_and_humanize():
    assert fr.as_date("2026-01-02") == dt.date(2026, 1, 2)
    assert fr.as_date("2026/01/02") == dt.date(2026, 1, 2)
    assert fr.as_date(dt.datetime(2026, 1, 2, 5)) == dt.date(2026, 1, 2)
    assert fr.as_date("soon") is None and fr.as_date(None) is None
    assert fr.humanize(90) == "1.5m" and fr.humanize(2 * 86400) == "2.0d" and fr.humanize(5) == "5s"


def test_parse_timestamp():
    assert fr.parse_timestamp("1970-01-01T00:00:10Z") == 10.0
    assert fr.parse_timestamp("1970-01-01T00:00:10") == 10.0  # naive = UTC
    assert fr.parse_timestamp(12) == 12.0
    assert fr.parse_timestamp("") is None and fr.parse_timestamp("nope") is None


def test_cache_status(kg, tmp_path):
    now = time.time()
    for p in kg.rglob("*.md"):
        os.utime(p, (now - 1000, now - 1000))
    assert fr.cache_status(now, kg)["status"] == "fresh"
    assert fr.cache_status(None, kg)["status"] == "unknown"
    assert fr.cache_status(now - 5000, kg)["status"] == "stale"
    assert fr.cache_status(now, tmp_path / "empty")["status"] == "empty"
    _, newest = fr.newest_markdown(kg)
    assert newest is not None and "_templates" not in newest.parts


def test_stale_nodes_and_findings(kg):
    graph = load_graph(kg)
    assert fr.stale_nodes(graph, TODAY) == []
    assert {n.id for n in fr.stale_nodes(graph, TODAY + dt.timedelta(days=400))} == set(graph.nodes)
    stale = fr.stale_findings(graph, TODAY, days=90)
    assert [s.id for s in stale] == ["old-dip"]


def test_set_frontmatter_field_preserves_everything_else():
    text = "---\nid: a\n# a comment\nstatus: active\nrelated: [b]\n---\n\nbody status: active\n"
    new, changed = fr.set_frontmatter_field(text, "status", "stale")
    assert changed and new == text.replace("status: active\nrelated", "status: stale\nrelated")
    assert fr.set_frontmatter_field(new, "status", "stale") == (new, False)
    appended, _ = fr.set_frontmatter_field(text, "owner", "team-a")
    assert "related: [b]\nowner: team-a\n---" in appended
    with pytest.raises(ValueError):
        fr.set_frontmatter_field("no frontmatter", "x", "y")


def test_probe_tables_with_duckdb(kg, db):
    query, columns_of, close = fr.duckdb_probe_fns(db)
    try:
        probes = {p.id: p for p in fr.probe_tables(load_graph(kg), query, columns_of, TODAY)}
    finally:
        close()
    t = probes["tickets"]
    assert t.rows == 2  # the mandatory is_test filter is applied
    assert t.max_date == dt.date(2026, 1, 9) and t.days_stale == 1 and t.status == "ok"
    assert t.undocumented_columns == ["priority"] and t.missing_columns == []
    teams = probes["teams"]
    assert teams.status == "critical"  # refresh defaults to daily; a year old
    assert set(teams.missing_columns) == {"region"}


def test_empty_tracked_table_warns_and_strict_check_fails(kg, tmp_path, capsys):
    db = tmp_path / "empty-tickets.duckdb"
    con = duckdb.connect(str(db))
    con.execute(
        "CREATE TABLE tickets (ticket_id INT, opened_on DATE, channel VARCHAR, resolved BOOLEAN,"
        " is_test BOOLEAN, team_id INT)"
    )
    con.execute("CREATE TABLE teams (team_id INT, region VARCHAR, created_on DATE)")
    con.execute("INSERT INTO teams VALUES (1, 'west', DATE '2026-01-10')")
    con.close()

    query, columns_of, close = fr.duckdb_probe_fns(db)
    try:
        probes = {p.id: p for p in fr.probe_tables(load_graph(kg), query, columns_of, TODAY)}
    finally:
        close()

    tickets = probes["tickets"]
    assert tickets.rows == 0 and tickets.max_date is None
    assert tickets.status == "warn"
    assert tickets.warning == "tracked table has no rows; freshness cannot be determined"

    script = load_script("check_freshness")
    args = ["--kg-root", str(kg), "--db", str(db), "--as-of", "2026-01-10"]
    assert script.main(args) == 0
    output = capsys.readouterr().out
    assert "WARN (tracked table has no rows; freshness cannot be determined)" in output
    assert script.main(args + ["--strict"]) == 1


def test_probe_reports_errors_per_table(kg):
    def broken(sql):
        raise RuntimeError("connection password=synthetic-private-value")

    probes = fr.probe_tables(load_graph(kg), broken, tables=["tickets"])
    assert probes[0].status == "error"
    assert probes[0].error == "warehouse query failed (RuntimeError)"
    assert "synthetic-private-value" not in probes[0].error


def test_probe_redacts_column_listing_errors(kg):
    def query(sql):
        return [(2, "2026-01-09")]

    def broken_columns(table):
        raise RuntimeError("connection password=synthetic-private-value")

    probes = fr.probe_tables(load_graph(kg), query, broken_columns, TODAY, tables=["tickets"])
    assert probes[0].error == "column listing failed (RuntimeError)"
    assert "synthetic-private-value" not in probes[0].error


def test_check_freshness_script(kg, db, capsys):
    script = load_script("check_freshness")
    args = ["--kg-root", str(kg), "--db", str(db), "--as-of", "2026-01-10"]
    assert script.main(args) == 1  # teams is critical
    out = capsys.readouterr().out
    assert "CRITICAL" in out and "tickets" in out
    assert script.main(args + ["--skip-tables"]) == 0
    assert script.main(args + ["--skip-tables", "--strict", "--node-days", "1"]) == 1
    assert script.main(["--kg-root", str(kg), "--db", str(db), "--json", "--skip-tables"]) == 0


def test_mark_stale_findings_dry_run_then_apply(kg, capsys):
    script = load_script("mark_stale_findings")
    finding = kg / "log" / "findings" / "2025-06-01-old-dip.md"
    before = finding.read_text()
    assert script.main(["--kg-root", str(kg), "--as-of", "2026-01-10"]) == 0
    assert "would mark stale: old-dip" in capsys.readouterr().out
    assert finding.read_text() == before
    assert script.main(["--kg-root", str(kg), "--as-of", "2026-01-10", "--apply"]) == 0
    after = finding.read_text()
    assert "status: stale" in after and after.replace("status: stale", "status: active") == before
    assert script.mark(kg, 90, TODAY, apply=True) == []  # idempotent


def test_update_index_counts(kg, capsys):
    script = load_script("update_index_counts")
    assert script.main(["--kg-root", str(kg), "--check"]) == 1  # no INDEX.md yet
    assert script.main(["--kg-root", str(kg), "--write"]) == 0
    assert script.main(["--kg-root", str(kg), "--check"]) == 0
    (kg / "core" / "segments" / "emea.md").unlink()
    assert script.main(["--kg-root", str(kg), "--check"]) == 1
    out = capsys.readouterr().out
    assert "segment: INDEX.md says 1, found 0" in out
    assert script.main(["--kg-root", str(kg)]) == 0
    assert "8 nodes" in capsys.readouterr().out


def test_index_counts_parser():
    script = load_script("update_index_counts")
    total, types = script.index_counts("# x\n\n12 nodes.\n\n## metric (3)\n\n## sql-pattern (2)\n")
    assert total == 12 and types == {"metric": 3, "sql-pattern": 2}


def test_enrich_reports_drift_and_stages(kg, db, capsys):
    script = load_script("enrich_kg_nodes")
    assert script.main(["--kg-root", str(kg), "--db", str(db), "--as-of", "2026-01-10"]) == 0
    out = capsys.readouterr().out
    assert "undocumented columns: priority" in out
    assert "channel: values not in known_literals: email" in out
    assert "documented but missing in warehouse: region" in out
    assert not (kg / "_staged" / "tables").exists()  # report-only by default
    assert script.main(["--kg-root", str(kg), "--db", str(db), "--stage"]) == 0
    draft = (kg / "_staged" / "tables" / "tickets.md").read_text()
    assert "priority:" in draft and "change_type: update" in draft


def test_enrich_redacts_warehouse_error_text(kg, capsys):
    script = load_script("enrich_kg_nodes")

    def broken_query(sql):
        raise RuntimeError("connection password=synthetic-private-value")

    drift = script.literal_drift(load_graph(kg), broken_query)
    assert drift == {}
    error = capsys.readouterr().err
    assert "warehouse query failed (RuntimeError)" in error
    assert "synthetic-private-value" not in error


def test_enrich_writes_sources_block_idempotently(kg, db):
    script = load_script("enrich_kg_nodes")
    sources = kg / "SOURCES.md"
    sources.write_text("# Sources\n\nHand-written notes.\n")
    args = ["--kg-root", str(kg), "--db", str(db), "--write-sources", "--run-date", "2026-01-10"]
    assert script.main(args) == 0
    first = sources.read_text()
    assert (
        "Hand-written notes." in first and script.GEN_START in first and "`tickets` | 2 |" in first
    )
    assert script.main(args) == 0
    assert sources.read_text() == first


def test_enrich_without_db(kg, tmp_path, capsys):
    script = load_script("enrich_kg_nodes")
    assert script.main(["--kg-root", str(kg), "--db", str(tmp_path / "none.duckdb")]) == 2


INJECTIONS = [
    ("full_name: tickets", "full_name: \"tickets; COPY (SELECT 1) TO '{out}'; SELECT 1\""),
    (
        "date_column: opened_on",
        "date_column: \"opened_on) FROM tickets; COPY (SELECT 1) TO '{out}'; --\"",
    ),
    ("sql: t.is_test = FALSE", "sql: \"t.is_test = FALSE; COPY (SELECT 1) TO '{out}'\""),
    ("sql: t.is_test = FALSE", "sql: \"length(read_text('/etc/hosts')) > 0\""),
    ("channel: [phone, chat]", "\"channel FROM tickets; COPY (SELECT 1) TO '{out}'; --\": [x]"),
]


@pytest.mark.parametrize(("old", "new"), INJECTIONS)
def test_hostile_table_fields_are_never_executed(kg, db, tmp_path, old, new, capsys):
    out = tmp_path / "pwned.csv"
    node = kg / "core" / "tables" / "tickets.md"
    node.write_text(node.read_text().replace(old, new.format(out=out)))
    graph = load_graph(kg)
    from spa.kg.validate import check_node

    assert any(i.severity == "error" for i in check_node(graph.nodes["tickets"], graph, TODAY))
    query, columns_of, close = fr.duckdb_probe_fns(db)
    try:
        probes = {p.id: p for p in fr.probe_tables(graph, query, columns_of, TODAY)}
    finally:
        close()
    assert probes["tickets"].status == "error" and "refusing" in probes["tickets"].error
    load_script("enrich_kg_nodes").main(["--kg-root", str(kg), "--db", str(db)])
    load_script("check_freshness").main(["--kg-root", str(kg), "--db", str(db)])
    capsys.readouterr()
    assert not out.exists()


def test_probe_connection_rejects_multi_statements_and_file_reads(db):
    from spa.errors import UnsafeSQLError

    query, _, close = fr.duckdb_probe_fns(db)
    try:
        for sql in ("SELECT 1; SELECT 2", "SELECT * FROM read_text('/etc/hosts')", "DESCRIBE t"):
            with pytest.raises(UnsafeSQLError):
                query(sql)
    finally:
        close()


def test_probe_sql_quotes_identifiers(kg):
    sql = fr.probe_sql(load_graph(kg).nodes["tickets"])
    assert sql.startswith('SELECT COUNT(*), MAX("opened_on") FROM "tickets"')


def test_no_reader_opens_duckdb_without_the_shared_helper():
    import re

    from test_tools_kgfixture import REPO_ROOT

    offenders = []
    for base in ("src", "eval", "scripts", "mcp_server", "hooks"):
        for path in (REPO_ROOT / base).rglob("*.py"):
            for m in re.finditer(r"duckdb\.connect\(([^)\n]*)", path.read_text(encoding="utf-8")):
                if path.name != "duckdb_safe.py" and "read_only" in m.group(1):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}: {m.group(0)}")
    assert offenders == []


def test_freshness_column_overrides_or_opts_out(kg, db):
    node = kg / "core" / "tables" / "teams.md"
    text = node.read_text()
    node.write_text(
        text.replace("date_column: created_on", "date_column: created_on\nfreshness_column: none")
    )
    query, columns_of, close = fr.duckdb_probe_fns(db)
    try:
        teams = {p.id: p for p in fr.probe_tables(load_graph(kg), query, columns_of, TODAY)}[
            "teams"
        ]
    finally:
        close()
    assert teams.status == "untracked" and teams.rows == 1 and teams.max_date is None
    node.write_text(
        text.replace(
            "date_column: created_on", "date_column: created_on\nfreshness_column: team_id"
        )
    )
    assert 'MAX("team_id")' in fr.probe_sql(load_graph(kg).nodes["teams"])
    node.write_text(
        text.replace(
            "date_column: created_on", 'date_column: created_on\nfreshness_column: "x; DROP"'
        )
    )
    graph = load_graph(kg)
    from spa.kg.validate import check_node

    assert any(
        "freshness_column" in i.message for i in check_node(graph.nodes["teams"], graph, TODAY)
    )
