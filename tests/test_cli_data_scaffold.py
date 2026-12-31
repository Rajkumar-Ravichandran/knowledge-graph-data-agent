import json
import re
from pathlib import Path

import duckdb
import pandas as pd
import pytest

import spa.cli as cli
from spa.cli import main
from spa.data.generate import GROUND_TRUTH, Config, build_tables, write_warehouse
from spa.errors import SpaError
from spa.evals.baseline import answer
from spa.evals.runner import compare_results, run_all
from spa.scaffold import draft_table_node, draft_unity_catalog_table, new_domain


@pytest.mark.parametrize("fmt", ["table", "json", "csv"])
def test_cli_rejects_large_formatted_output_without_partial_stdout(fmt, capsys):
    frame = pd.DataFrame({"value": ["a long result that exceeds this test limit"]})

    with pytest.raises(SpaError, match="above the 1-byte limit"):
        cli._print_df(frame, fmt, max_output_bytes=1)

    assert capsys.readouterr().out == ""


def test_sql_command_applies_configured_output_limit_without_partial_stdout(spa_env, capsys):
    status = main(
        [
            "sql",
            "--sql",
            "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE",
            "--format",
            "json",
            "--max-output-bytes",
            "1",
        ]
    )

    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    assert "above the 1-byte limit" in captured.err


def test_sql_command_exports_full_result_without_printing_rows(spa_env, capsys, tmp_path):
    output = tmp_path / "result.csv"
    status = main(
        [
            "sql",
            "--sql",
            "SELECT 'private sample' AS value",
            "--format",
            "csv",
            "--max-output-bytes",
            "1",
            "--out",
            str(output),
        ]
    )

    captured = capsys.readouterr()
    assert status == 0
    assert captured.out == f"Wrote 1 row ({output.stat().st_size:,} bytes) to {output}\n"
    assert "private sample" not in captured.out
    assert output.read_text(encoding="utf-8") == "value\nprivate sample\n"


def test_sql_spreadsheet_safe_csv_escapes_formula_like_text_and_preserves_numbers(
    spa_env, capsys, tmp_path
):
    output = tmp_path / "safe.csv"
    status = main(
        [
            "sql",
            "--sql",
            "SELECT '=1+1' AS equals_text, '  @SUM(A1:A2)' AS spaced_text, "
            "'+SUM(A1:A2)' AS plus_text, '-2' AS negative_text, "
            "-2 AS negative_number, 'plain' AS normal_text",
            "--format",
            "csv",
            "--spreadsheet-safe",
            "--out",
            str(output),
        ]
    )

    captured = capsys.readouterr()
    assert status == 0
    assert captured.err == ""
    assert output.read_text(encoding="utf-8") == (
        "equals_text,spaced_text,plus_text,negative_text,negative_number,normal_text\n"
        "'=1+1,'  @SUM(A1:A2),'+SUM(A1:A2),'-2,-2,plain\n"
    )


def test_sql_spreadsheet_safe_csv_applies_to_stdout(spa_env, capsys):
    status = main(
        [
            "sql",
            "--sql",
            "SELECT chr(9) || 'cmd' AS tab_prefix, chr(13) || '=1+1' AS cr_prefix",
            "--format",
            "csv",
            "--spreadsheet-safe",
        ]
    )

    captured = capsys.readouterr()
    assert status == 0
    assert captured.out == "tab_prefix,cr_prefix\n'\tcmd,\"'\r=1+1\"\n"
    assert captured.err == ""


def test_sql_spreadsheet_safe_requires_csv_before_query_execution(spa_env, capsys):
    status = main(["sql", "--sql", "SELECT 1 AS value", "--spreadsheet-safe", "--format", "json"])

    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    assert "--spreadsheet-safe requires --format csv" in captured.err


def test_sql_command_export_never_replaces_existing_path(spa_env, capsys, tmp_path):
    output = tmp_path / "result.csv"
    output.write_text("keep this file\n", encoding="utf-8")

    status = main(["sql", "--sql", "SELECT 1 AS value", "--format", "csv", "--out", str(output)])

    captured = capsys.readouterr()
    assert status == 1
    assert output.read_text(encoding="utf-8") == "keep this file\n"
    assert "refusing to replace it" in captured.err


def test_sql_command_export_never_follows_output_symlink(spa_env, capsys, tmp_path):
    protected = tmp_path / "protected.csv"
    protected.write_text("keep this file\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.symlink_to(protected)

    status = main(["sql", "--sql", "SELECT 1 AS value", "--format", "csv", "--out", str(output)])

    captured = capsys.readouterr()
    assert status == 1
    assert output.is_symlink()
    assert protected.read_text(encoding="utf-8") == "keep this file\n"
    assert "refusing to replace it" in captured.err


def test_generator_is_deterministic_and_keeps_truth_out_of_the_db(tmp_path):
    a = build_tables(Config(seed=3, n_customers=500, n_agents=20, base_daily_contacts=20))
    b = build_tables(Config(seed=3, n_customers=500, n_agents=20, base_daily_contacts=20))
    for name in a:
        assert a[name].equals(b[name])
    db = tmp_path / "x.duckdb"
    write_warehouse(db, Config(seed=3, n_customers=500, n_agents=20, base_daily_contacts=20))
    assert json.loads((tmp_path / "ground_truth.json").read_text()) == GROUND_TRUTH
    con = duckdb.connect(str(db), read_only=True)
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    assert tables == {"customers", "agents", "contacts", "surveys"}
    assert con.execute("SELECT typeof(contact_date) FROM contacts LIMIT 1").fetchone()[0] == "DATE"


def test_planted_anomalies_are_present(graph, spa_env):
    con = duckdb.connect(str(spa_env / "demo" / "acme.duckdb"), read_only=True)
    gap = con.execute(
        "SELECT COUNT(*) FROM surveys WHERE response_date "
        "BETWEEN DATE '2025-12-01' AND DATE '2025-12-03'"
    ).fetchone()[0]
    assert gap == 0
    tests = con.execute(
        "SELECT COUNT(*), MAX(handle_seconds) FROM contacts WHERE is_test"
    ).fetchone()
    assert tests[0] > 0 and tests[1] == 1


def test_cli_commands_end_to_end(spa_env, capsys, tmp_path):
    assert main(["kg", "resolve", "What is FCR?", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["tier"] == 1
    assert (
        main(
            [
                "metric",
                "fcr_rate",
                "--start",
                "2025-08-01",
                "--end",
                "2025-08-31",
                "--by",
                "channel",
                "--filter",
                "vendor=partner_b",
                "--format",
                "json",
            ]
        )
        == 0
    )
    rows = json.loads(capsys.readouterr().out)
    assert {r["channel"] for r in rows} == {"chat", "email", "phone"}
    assert main(["sql", "DELETE FROM contacts"]) == 1
    assert "Only SELECT" in capsys.readouterr().err
    assert main(["sql", "--sql", "SELECT 1 AS x", "--format", "csv"]) == 0
    assert capsys.readouterr().out.strip() == "x\n1"
    assert (
        main(
            [
                "sql",
                "--sql",
                "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE",
                "--case-sensitive-quoted-identifiers",
                "--no-cache",
                "--format",
                "json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)[0]["n"] > 0
    assert (
        main(
            [
                "sql",
                "--sql",
                'SELECT "C"."IS_TEST" FROM "CONTACTS" AS "C" WHERE "C"."IS_TEST" = FALSE',
                "--case-sensitive-quoted-identifiers",
            ]
        )
        == 1
    )
    assert "Table CONTACTS is not documented" in capsys.readouterr().err
    assert main(["sql"]) == 1
    out = tmp_path / "rca.md"
    assert (
        main(
            [
                "rca",
                "fcr_rate",
                "--baseline",
                "2025-07-21:2025-08-03",
                "--current",
                "2025-08-04:2025-08-17",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["judge", str(out), "--json"]) == 0
    verdict = json.loads(capsys.readouterr().out)
    assert verdict["verdict"] == "PASS" and verdict["grounding_checked"]
    out.write_text(out.read_text().replace("## Method", "## Notes"))
    assert main(["judge", str(out)]) == 1
    capsys.readouterr()
    assert main(["kg", "review"]) == 0
    capsys.readouterr()
    assert main(["kg", "review", "--impact", "partner-b-chat-fcr-recovery"]) == 1
    assert "No staged draft" in capsys.readouterr().err
    assert main(["kg", "review", "--approve", "ghost"]) == 1
    with pytest.raises(SystemExit):
        main(["rca", "fcr_rate", "--baseline", "nonsense", "--current", "2025-01-01:2025-01-02"])


def test_cli_redacts_connection_error_details(capsys, monkeypatch):
    from spa.sql import executor

    secret = "synthetic-private-password"

    def fail_query(*_args, **_kwargs):
        raise ConnectionError(f"warehouse connection password={secret}")

    monkeypatch.setattr(executor, "run_sql", fail_query)
    assert main(["sql", "SELECT 1"]) == 1
    message = capsys.readouterr().err
    assert "ConnectionError (details redacted)" in message
    assert secret not in message


def test_filter_parser_rejects_repeated_dimensions_and_normalizes_keys(spa_env, capsys):
    assert cli._filters([" channel = chat ", "vendor=partner_b"]) == {
        "channel": "chat",
        "vendor": "partner_b",
    }

    with pytest.raises(cli.SpaError, match="filter dimension 'channel'.*more than once"):
        cli._filters(["channel=chat", "channel=email"])

    assert (
        main(
            [
                "metric",
                "fcr_rate",
                "--start",
                "2025-08-01",
                "--end",
                "2025-08-31",
                "--filter",
                "channel=chat",
                "--filter",
                " channel = email",
            ]
        )
        == 1
    )
    assert "filter dimension 'channel'" in capsys.readouterr().err


def test_passthrough_cli_redacts_os_error_details(capsys, monkeypatch):
    secret = "synthetic-private-dsn"

    def fail_doctor(_args):
        raise OSError(f"connection failed dsn={secret}")

    monkeypatch.setitem(cli.PASS_THROUGH, "doctor", fail_doctor)
    assert main(["doctor"]) == 1
    message = capsys.readouterr().err
    assert "OSError (details redacted)" in message
    assert secret not in message


def test_kg_show_does_not_reopen_node_path_after_loading(tmp_path, capsys, monkeypatch):
    import spa.kg

    root = tmp_path / "kg"
    node_path = root / "core" / "metrics" / "metric.md"
    node_path.parent.mkdir(parents=True)
    node_path.write_text("---\nid: metric\ntitle: Metric\n---\npublic node\n", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("private fixture data\n", encoding="utf-8")
    real_load_graph = spa.kg.load_graph

    def load_graph_then_swap_path():
        graph = real_load_graph(root)
        node_path.unlink()
        node_path.symlink_to(outside)
        return graph

    monkeypatch.setattr(spa.kg, "load_graph", load_graph_then_swap_path)
    assert main(["kg", "show", "metric"]) == 0
    assert capsys.readouterr().out == "---\nid: metric\ntitle: Metric\n---\npublic node\n"


def test_new_domain_and_table_draft(tmp_path, spa_env):
    root = tmp_path / "kg"
    base = new_domain("billing", root)
    assert (base / "metrics").is_dir() and (base / "README.md").exists()
    with pytest.raises(FileExistsError):
        new_domain("billing", root)
    with pytest.raises(ValueError):
        new_domain("Bad Name", root)
    draft = draft_table_node("surveys", domain="billing", root=root)
    text = draft.read_text()
    assert "target_node: domains/billing/tables/surveys.md" in text
    assert "csat_score" in text and "TODO" in text
    with pytest.raises(ValueError):
        draft_table_node("surveys; drop table x", root=root)


def test_unity_catalog_table_metadata_is_staged_for_human_review(tmp_path, monkeypatch):
    import json

    from spa import scaffold

    payload = {
        "full_name": "unity.support.events",
        "comment": "One row per recorded support event.",
        "columns": [
            {"name": "event_id", "type_text": "BIGINT", "comment": "Stable event key."},
            {"name": "event_time", "type_text": "TIMESTAMP", "comment": "Event time."},
            {"name": "payload", "type_name": "STRING"},
        ],
    }
    seen = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, size):
            assert size == scaffold._UC_RESPONSE_LIMIT + 1
            return json.dumps(payload).encode()

    def fake_open(request, timeout):
        seen["request"] = request
        seen["timeout"] = timeout
        return Response()

    monkeypatch.setattr(scaffold, "_open_unity_catalog", fake_open)
    path = draft_unity_catalog_table(
        "unity.support.events",
        domain="billing",
        root=tmp_path / "kg",
    )

    draft = path.read_text(encoding="utf-8")
    assert seen["request"].method == "GET"
    assert seen["request"].full_url == (
        "http://127.0.0.1:8080/api/2.1/unity-catalog/tables/unity.support.events"
    )
    assert seen["request"].get_header("Authorization") is None
    assert seen["timeout"] == 5
    assert "target_node: domains/billing/tables/events.md" in draft
    assert "full_name: unity.support.events" in draft
    assert "Stable event key." in draft and "Unity Catalog type: BIGINT" in draft
    assert "TODO (Unity Catalog type: STRING)" in draft
    assert "One row per recorded support event." in draft
    assert "change_type: new" in draft


@pytest.mark.parametrize(
    "table,base_url,message",
    [
        ("unity.support", "http://127.0.0.1:8080", "catalog.schema.table"),
        (
            "unity.support.events",
            "http://user:secret@127.0.0.1:8080",
            "without credentials",
        ),
        (
            "unity.support.events",
            "http://127.0.0.1:8080/proxy",
            "origin or the Unity Catalog API path",
        ),
        (
            "unity.support.events",
            "https://catalog.example.com",
            "--allow-remote",
        ),
    ],
)
def test_unity_catalog_metadata_rejects_unsafe_names_and_urls(table, base_url, message):
    with pytest.raises(ValueError, match=message):
        draft_unity_catalog_table(table, base_url=base_url)


def test_unity_catalog_metadata_rejects_duplicate_json_keys(tmp_path, monkeypatch):
    from spa import scaffold

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            return b'{"full_name":"unity.support.events","full_name":"other", "columns": []}'

    monkeypatch.setattr(scaffold, "_open_unity_catalog", lambda *_args, **_kwargs: Response())
    with pytest.raises(ValueError, match="invalid or duplicate-key JSON"):
        draft_unity_catalog_table("unity.support.events", root=tmp_path / "kg")


def test_unity_catalog_metadata_rejects_duplicate_columns_before_staging(tmp_path, monkeypatch):
    from spa import scaffold

    payload = {
        "full_name": "unity.support.events",
        "columns": [
            {"name": "event_id", "type_text": "BIGINT"},
            {"name": "event_id", "type_text": "STRING"},
        ],
    }

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            return json.dumps(payload).encode()

    monkeypatch.setattr(scaffold, "_open_unity_catalog", lambda *_args, **_kwargs: Response())
    root = tmp_path / "kg"
    with pytest.raises(ValueError, match="duplicate column"):
        draft_unity_catalog_table("unity.support.events", root=root)
    assert not (root / "_staged").exists()


def test_unity_catalog_remote_endpoint_requires_explicit_https_opt_in(tmp_path, monkeypatch):
    from spa import scaffold

    payload = {
        "full_name": "unity.support.events",
        "columns": [{"name": "event_id", "type_text": "BIGINT"}],
    }
    seen = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            return json.dumps(payload).encode()

    def fake_open(request, timeout):
        seen["url"] = request.full_url
        return Response()

    monkeypatch.setattr(scaffold, "_open_unity_catalog", fake_open)
    draft_unity_catalog_table(
        "unity.support.events",
        base_url="https://catalog.example.com",
        allow_remote=True,
        root=tmp_path / "kg",
    )
    assert seen["url"] == (
        "https://catalog.example.com/api/2.1/unity-catalog/tables/unity.support.events"
    )


def test_unity_catalog_http_redirect_is_rejected(tmp_path, monkeypatch):
    from urllib.error import HTTPError

    from spa import scaffold

    def redirect(*_args, **_kwargs):
        raise HTTPError("http://127.0.0.1:8080/", 302, "Found", {}, None)

    monkeypatch.setattr(scaffold, "_open_unity_catalog", redirect)
    with pytest.raises(ValueError, match="redirected the request"):
        draft_unity_catalog_table("unity.support.events", root=tmp_path / "kg")


def test_unity_catalog_redirect_handler_does_not_follow_redirects():
    from spa.scaffold import _NoRedirect

    assert _NoRedirect.redirect_request(None, None, None, None, None, None) is None


def test_unity_catalog_cli_uses_review_staging_and_reports_human_steps(monkeypatch, capsys):
    from spa import scaffold

    monkeypatch.setattr(
        scaffold,
        "draft_unity_catalog_table",
        lambda table, **kwargs: Path("knowledge_graph/_staged/events.md"),
    )
    status = main(
        [
            "kg",
            "draft-unity-catalog-table",
            "unity.support.events",
            "--base-url",
            "http://localhost:8080",
            "--allow-remote",
            "--domain",
            "billing",
        ]
    )

    output = capsys.readouterr().out
    assert status == 0
    assert "knowledge_graph/_staged/events.md" in output
    assert "spa kg review approve events" in output


def test_baseline_agent_and_result_comparison(graph):
    sql = answer("What was FCR between 2025-08-04 and 2025-08-17 by vendor and channel?", graph)
    assert "GROUP BY 1, 2" in sql
    assert answer("What is FCR?", graph) is None
    import pandas as pd

    gold = pd.DataFrame({"channel": ["a", "b"], "fcr_rate": [0.5, 0.25]})
    same = pd.DataFrame({"fcr_rate": [0.25, 0.5], "channel": ["b", "a"], "volume": [1, 2]})
    assert compare_results(same, gold, "fcr_rate")[0]
    assert not compare_results(same.assign(fcr_rate=[0.2, 0.5]), gold, "fcr_rate")[0]
    assert not compare_results(same.drop(columns="fcr_rate"), gold, "fcr_rate")[0]


def test_agent_eval_suites_pass_with_baseline(spa_env):
    report = run_all(write=False)
    scores = {s["suite"]: s["score"] for s in report["summary"]}
    assert scores == {"resolver": 1.0, "sql": 1.0, "rca": 1.0}, report["items"]


def test_cli_reports_warehouse_and_input_errors_in_one_line(spa_env, capsys, tmp_path):
    assert main(["sql", "--sql", "SELECT c.nope FROM contacts c WHERE c.is_test = FALSE"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error:") and "Traceback" not in err
    assert (
        main(
            [
                "metric",
                "fcr_rate",
                "--start",
                "2025-01-01",
                "--end",
                "2025-01-31",
                "--filter",
                "vendor",
            ]
        )
        == 1
    )
    assert "dimension=value" in capsys.readouterr().err
    assert main(["kg", "validate", "--files", str(tmp_path / "nope.md")]) == 1
    (tmp_path / "x.md").write_text("hello")
    assert main(["kg", "validate", "--files", str(tmp_path / "x.md")]) == 1
    assert main(["judge", str(tmp_path / "x.md"), "--require-evidence"]) == 1


def test_result_comparison_requires_every_gold_column():
    import pandas as pd

    gold = pd.DataFrame({"channel": ["a", "b"], "fcr_rate": [0.5, 0.25]})
    renamed = pd.DataFrame({"chan": ["b", "a"], "fcr_rate": [0.5, 0.25]})
    ok, why = compare_results(renamed, gold, "fcr_rate")
    assert not ok and "channel" in why


def test_todo_drafts_cannot_be_approved(tmp_path, spa_env):
    from spa.kg import review

    root = tmp_path / "kg"
    draft_table_node("surveys", root=root)
    [d] = review.list_drafts(root)
    assert any("TODO placeholders" in p.message for p in review.check_draft(d, root))


def test_cache_clear_and_malformed_evidence(spa_env, capsys, tmp_path):
    assert main(["cache", "clear"]) == 0
    assert "Removed" in capsys.readouterr().out
    report = tmp_path / "r.md"
    report.write_text("## Answer\n\nx\n")
    for payload in ("[1, 2]", '{"numbers": "abc"}', '{"numbers": [1, "x"]}', "{not json"):
        (tmp_path / "e.json").write_text(payload)
        assert main(["judge", str(report), "--evidence", str(tmp_path / "e.json")]) == 1
        err = capsys.readouterr().err
        assert err.startswith("error:") and "Traceback" not in err


def test_judge_cli_accepts_and_validates_locked_non_rca_sections(spa_env, capsys, tmp_path):
    report = tmp_path / "review.md"
    sections = {
        "Answer": "Overall, FCR is below target.",
        "Evidence": "FCR actual: 0.75; prior: 0.80.",
        "Method": "Compared the completed week with its prior week.",
        "Caveats": "No material data incidents were found.",
        "SIGNALS": "SIGNAL | metric=fcr_rate | segment=all | direction=down | value=0.750",
    }
    report.write_text("\n\n".join(f"## {name}\n\n{body}" for name, body in sections.items()))
    evidence_path = report.with_suffix(".evidence.json")
    evidence_path.write_text(json.dumps({"numbers": [0.75, 0.8], "locked_sections": sections}))
    assert main(["judge", str(report), "--require-evidence", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "PASS"

    report.write_text(report.read_text().replace("actual: 0.75", "actual: 0.70"))
    assert main(["judge", str(report), "--require-evidence"]) == 1
    assert "L1 verdict: FAIL" in capsys.readouterr().out

    evidence_path.write_text(json.dumps({"numbers": [0.75], "locked_sections": {"Answer": "x"}}))
    assert main(["judge", str(report)]) == 1
    assert "locked_sections" in capsys.readouterr().err


def _rca_report(tmp_path, capsys, metric, baseline, current):
    out = tmp_path / f"{metric}.md"
    assert (
        main(["rca", metric, "--baseline", baseline, "--current", current, "--out", str(out)]) == 0
    )
    capsys.readouterr()
    return out, out.read_text()


def test_judge_cli_round7_attacks(spa_env, capsys, tmp_path):
    fcr, fmd = _rca_report(
        tmp_path, capsys, "fcr_rate", "2025-07-21:2025-08-03", "2025-08-04:2025-08-17"
    )
    aht, amd = _rca_report(
        tmp_path, capsys, "aht_minutes", "2025-01-01:2025-06-30", "2025-07-01:2025-12-31"
    )
    ns, nmd = _rca_report(
        tmp_path, capsys, "fcr_rate", "2025-03-03:2025-03-09", "2025-03-10:2025-03-16"
    )
    for path, _md in ((fcr, fmd), (aht, amd), (ns, nmd)):
        assert main(["judge", str(path), "--require-evidence"]) == 0, path
    capsys.readouterr()
    p_text = re.search(r"p = \d\.\d{4}", fmd).group(0)
    invalid_dimension = re.sub(r"vendorxchannel = [^\s(]+", "vendor = partner_a", fmd, count=1)
    table_prefix, table_marker, driver_table = fmd.partition("| dimension | top slice |")
    assert table_marker
    invalid_top_slice = (
        table_prefix + table_marker + driver_table.replace("partner_b|chat", "partner_a|email", 1)
    )
    attacks = [
        (aht, amd, amd.replace("from 8.54 to 8.36", "from 854 to 836", 1)),
        (fcr, fmd, fmd.replace("71.1%", "0.711%", 1)),
        (fcr, fmd, fmd.replace(p_text, "p-value was 0.711")),
        (fcr, fmd, fmd.replace("(all contacts).", "(all contacts), a non-significant move.", 1)),
        (
            ns,
            nmd,
            nmd.replace(
                "No root cause is reported.", "This is a statistically significant change."
            ),
        ),
        (
            ns,
            nmd,
            nmd.replace(
                "No root cause is reported.", "The decline is concentrated in vendor = partner_b."
            ),
        ),
        (fcr, fmd, invalid_dimension),
        (fcr, fmd, invalid_top_slice),
        (fcr, fmd, re.sub(r"\((2025-07-21) to (2025-08-03)", r"(\1 – \2", fmd, count=1)),
        (fcr, fmd, "# fcr_rate rose to 71.1%\n\n" + fmd),
    ]
    for path, original, text in attacks:
        assert text != original, text[:80]
        path.write_text(text)
        assert main(["judge", str(path)]) == 1, text[:200]
        capsys.readouterr()
        path.write_text(original)
