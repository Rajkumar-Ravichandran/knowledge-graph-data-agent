from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from spa.cli import main
from spa.kg.change_impact import ChangeImpactError, analyze_change_impact
from spa.kg.loader import Graph, Node


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _graph(root: Path) -> Graph:
    table_path = root / "core" / "tables" / "contacts.md"
    metric_path = root / "core" / "metrics" / "fcr_rate.md"
    table = Node(
        id="contacts",
        type="table",
        path=table_path,
        meta={"id": "contacts", "type": "table", "full_name": "contacts"},
        body="",
    )
    metric = Node(
        id="fcr_rate",
        type="metric",
        path=metric_path,
        meta={
            "id": "fcr_rate",
            "type": "metric",
            "title": "First-contact resolution",
            "table": "contacts",
            "related": ["contacts"],
        },
        body="",
    )
    return Graph(root=root, nodes={table.id: table, metric.id: metric})


def _repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    (root / "pipeline.sql").write_text("SELECT 1;\n", encoding="utf-8")
    _git(root, "add", "pipeline.sql")
    _git(root, "commit", "-qm", "baseline")
    return root, _git(root, "rev-parse", "HEAD")


def test_change_impact_maps_modified_and_untracked_sql_to_metric(tmp_path: Path):
    root, base = _repo(tmp_path)
    (root / "pipeline.sql").write_text(
        "CREATE TABLE mart.daily AS SELECT resolved_first_contact FROM contacts;\n",
        encoding="utf-8",
    )
    (root / "new_query.sql").write_text("SELECT COUNT(*) FROM contacts;\n", encoding="utf-8")

    report = analyze_change_impact(_graph(root), root, base)

    assert report["files_analyzed"] == 2
    assert {item["path"] for item in report["files"]} == {
        "pipeline.sql",
        "new_query.sql",
    }
    pipeline = next(item for item in report["files"] if item["path"] == "pipeline.sql")
    assert pipeline["source_tables"] == ["contacts"]
    assert pipeline["target_tables"] == ["mart.daily"]
    assert pipeline["potential_metrics"] == ["fcr_rate"]
    assert report["unmapped_tables"] == ["mart.daily"]
    assert [metric["id"] for metric in report["potential_metrics"]] == ["fcr_rate"]


def test_change_impact_reads_deleted_sql_from_base(tmp_path: Path):
    root, base = _repo(tmp_path)
    (root / "pipeline.sql").write_text(
        "SELECT resolved_first_contact FROM contacts;\n", encoding="utf-8"
    )
    _git(root, "add", "pipeline.sql")
    _git(root, "commit", "-qm", "add lineage")
    base_with_sql = _git(root, "rev-parse", "HEAD")
    (root / "pipeline.sql").unlink()

    report = analyze_change_impact(_graph(root), root, base_with_sql)

    assert report["files_analyzed"] == 1
    assert report["files"][0]["change_type"] == "D"
    assert report["files"][0]["source_tables"] == ["contacts"]
    assert report["potential_metrics"][0]["id"] == "fcr_rate"


def test_change_impact_reads_committed_changes_after_base(tmp_path: Path):
    root, base = _repo(tmp_path)
    (root / "pipeline.sql").write_text(
        "SELECT resolved_first_contact FROM contacts;\n", encoding="utf-8"
    )
    _git(root, "add", "pipeline.sql")
    _git(root, "commit", "-qm", "add committed query")

    report = analyze_change_impact(_graph(root), root, base)

    assert report["files_analyzed"] == 1
    assert report["files"][0]["potential_metrics"] == ["fcr_rate"]


def test_change_impact_keeps_removed_table_dependencies_visible(tmp_path: Path):
    root, _ = _repo(tmp_path)
    (root / "pipeline.sql").write_text(
        "SELECT resolved_first_contact FROM contacts;\n", encoding="utf-8"
    )
    _git(root, "add", "pipeline.sql")
    _git(root, "commit", "-qm", "read contacts")
    base = _git(root, "rev-parse", "HEAD")
    (root / "pipeline.sql").write_text(
        "SELECT response_date FROM surveys;\n", encoding="utf-8"
    )

    report = analyze_change_impact(_graph(root), root, base)

    pipeline = report["files"][0]
    assert pipeline["source_tables"] == ["surveys"]
    assert pipeline["prior_source_tables"] == ["contacts"]
    assert pipeline["added_source_tables"] == ["surveys"]
    assert pipeline["removed_source_tables"] == ["contacts"]
    assert pipeline["potential_metrics"] == ["fcr_rate"]
    assert [metric["id"] for metric in report["potential_metrics"]] == ["fcr_rate"]


def test_change_impact_reads_deleted_sql_with_colon_in_name(tmp_path: Path):
    root, base = _repo(tmp_path)
    path = root / "query:archive.sql"
    path.write_text("SELECT resolved_first_contact FROM contacts;\n", encoding="utf-8")
    _git(root, "add", "query:archive.sql")
    _git(root, "commit", "-qm", "add colon path")
    base_with_sql = _git(root, "rev-parse", "HEAD")
    path.unlink()

    report = analyze_change_impact(_graph(root), root, base_with_sql)

    assert report["files"][0]["path"] == "query:archive.sql"
    assert report["potential_metrics"][0]["id"] == "fcr_rate"


def test_change_impact_ignores_docs_and_sensitive_paths(tmp_path: Path):
    root, base = _repo(tmp_path)
    (root / "README.md").write_text("SELECT * FROM contacts", encoding="utf-8")
    (root / ".env.local").write_text("SELECT * FROM contacts", encoding="utf-8")

    report = analyze_change_impact(_graph(root), root, base)

    assert report["files_analyzed"] == 0
    assert report["potential_metrics"] == []
    assert report["filtered_sensitive_or_generated_files"] == 1
    assert ".env.local" not in str(report)


def test_change_impact_extracts_sql_from_python(tmp_path: Path):
    root, base = _repo(tmp_path)
    (root / "job.py").write_text(
        'QUERY = """SELECT resolved_first_contact FROM contacts"""\n',
        encoding="utf-8",
    )

    report = analyze_change_impact(_graph(root), root, base)

    assert report["files_analyzed"] == 1
    assert report["files"][0]["path"] == "job.py"
    assert report["files"][0]["potential_metrics"] == ["fcr_rate"]


def test_change_impact_marks_parse_fallback_as_incomplete(tmp_path: Path):
    root, base = _repo(tmp_path)
    (root / "pipeline.sql").write_text("SELECT FROM WHERE ((( FROM contacts", encoding="utf-8")

    report = analyze_change_impact(_graph(root), root, base)

    item = report["files"][0]
    assert item["parse_fallbacks"] > 0
    assert "fallback used" in item["lineage_note"]
    assert item["potential_metrics"] == ["fcr_rate"]


def test_change_impact_reports_invalid_base(tmp_path: Path):
    root, _ = _repo(tmp_path)

    with pytest.raises(ChangeImpactError, match="could not resolve base"):
        analyze_change_impact(_graph(root), root, "missing-base")


def test_change_impact_cli_shows_removed_dependencies(tmp_path: Path, monkeypatch, capsys):
    root, _ = _repo(tmp_path)
    (root / "pipeline.sql").write_text(
        "SELECT resolved_first_contact FROM contacts;\n", encoding="utf-8"
    )
    _git(root, "add", "pipeline.sql")
    _git(root, "commit", "-qm", "read contacts")
    base = _git(root, "rev-parse", "HEAD")
    (root / "pipeline.sql").write_text(
        "SELECT response_date FROM surveys;\n", encoding="utf-8"
    )
    monkeypatch.setattr("spa.kg.load_graph", lambda: _graph(root))
    monkeypatch.chdir(root)

    assert main(["kg", "change-impact", "--base", base]) == 0

    output = capsys.readouterr().out
    assert "added reads: surveys" in output
    assert "removed reads: contacts" in output
    assert "potential metrics: fcr_rate" in output


def test_change_impact_cli_emits_json(tmp_path: Path, monkeypatch, capsys):
    root, base = _repo(tmp_path)
    (root / "pipeline.sql").write_text(
        "SELECT resolved_first_contact FROM contacts;\n", encoding="utf-8"
    )
    monkeypatch.setattr("spa.kg.load_graph", lambda: _graph(root))
    monkeypatch.chdir(root)

    assert main(["kg", "change-impact", "--base", base, "--json"]) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["files_analyzed"] == 1
    assert output["potential_metrics"][0]["id"] == "fcr_rate"
