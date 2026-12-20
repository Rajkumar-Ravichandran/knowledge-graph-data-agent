from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from spa.cli import main
from spa.kg.loader import load_graph
from spa.kg.provenance import audit_provenance, source_impact
from spa.paths import KG_ROOT

SOURCE_BACKED_TYPES = {
    "business-context",
    "data-incident",
    "dimension",
    "dimension-value",
    "entity",
    "finding",
    "lexicon",
    "metric",
    "segment",
    "sql-pattern",
    "table",
    "vendor",
}


def _write_node(root: Path, path: str, body: str, last_verified: str | None = None) -> Path:
    node_path = root / path
    node_path.parent.mkdir(parents=True, exist_ok=True)
    node_id = node_path.stem
    verified = f"last_verified: {last_verified}\n" if last_verified else ""
    node_path.write_text(
        f"---\nid: {node_id}\ntitle: {node_id}\ntype: {node_path.parent.name[:-1]}\n"
        f"{verified}---\n{body}",
        encoding="utf-8",
    )
    return node_path


def _registry(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "SOURCES.md").write_text(
        "An example source id `src-inline-example` is not a registry entry.\n\n"
        "| id | source |\n|---|---|\n"
        "| `src-known` | Demo generator |\n",
        encoding="utf-8",
    )


def test_source_registry_reads_table_entries_only(tmp_path):
    _registry(tmp_path)
    _write_node(tmp_path, "core/metrics/one.md", "## Source\n`src-known`\n")

    report = audit_provenance(load_graph(tmp_path))

    assert report.registered_sources == {"src-known"}
    assert report.cited_nodes == 1


def test_source_registry_rejects_duplicate_ids(tmp_path):
    _registry(tmp_path)
    with (tmp_path / "SOURCES.md").open("a", encoding="utf-8") as registry:
        registry.write("| `src-known` | Duplicate entry |\n")
    _write_node(tmp_path, "core/metrics/one.md", "## Source\n`src-known`\n")

    with pytest.raises(ValueError, match="duplicate source id 'src-known'"):
        audit_provenance(load_graph(tmp_path))


def test_audit_reports_missing_and_unregistered_citations(tmp_path):
    _registry(tmp_path)
    _write_node(tmp_path, "core/metrics/known.md", "## Source\n`src-known`\n")
    _write_node(tmp_path, "core/metrics/unknown.md", "## Source\n`src-missing`\n")
    _write_node(tmp_path, "core/tables/uncited.md", "## Purpose\nNo citation.\n")

    report = audit_provenance(load_graph(tmp_path))

    assert report.total_nodes == 3
    assert report.cited_nodes == 1
    assert report.cited_by_type == {"metric": 1}
    assert report.total_by_type == {"metric": 2, "table": 1}
    assert report.missing_citations == [
        "core/metrics/unknown.md",
        "core/tables/uncited.md",
    ]
    assert report.unknown_citations == [("core/metrics/unknown.md", "src-missing")]


def test_cli_can_fail_on_missing_sources_and_list_affected_nodes(tmp_path, monkeypatch, capsys):
    _registry(tmp_path)
    _write_node(tmp_path, "core/metrics/uncited.md", "## Definition\nA metric.\n")
    import spa.kg.loader

    monkeypatch.setattr(spa.kg.loader, "KG_ROOT", tmp_path)

    assert main(["kg", "provenance", "--details", "--fail-missing"]) == 1
    output = capsys.readouterr().out
    assert "Source coverage: 0/1 nodes (0.0%)" in output
    assert "core/metrics/uncited.md" in output


def test_citations_outside_source_section_do_not_count(tmp_path):
    _registry(tmp_path)
    _write_node(
        tmp_path,
        "core/metrics/mentioned.md",
        "## Definition\nThis mentions `src-known` but is not a citation.\n",
    )

    report = audit_provenance(load_graph(tmp_path))

    assert report.cited_nodes == 0
    assert report.missing_citations == ["core/metrics/mentioned.md"]


def test_source_impact_lists_only_matching_live_nodes_in_stable_order(tmp_path):
    _registry(tmp_path)
    _write_node(
        tmp_path,
        "core/metrics/z_metric.md",
        "## Source\n`src-other` and `src-known`\n",
        last_verified="2026-11-24",
    )
    _write_node(tmp_path, "core/tables/a_table.md", "## Source\n`src-known`\n")
    _write_node(tmp_path, "core/metrics/not-a-match.md", "## Definition\n`src-known`\n")

    impact = source_impact(load_graph(tmp_path), "src-known")

    assert [(node.id, node.type, node.path) for node in impact] == [
        ("a_table", "table", "core/tables/a_table.md"),
        ("z_metric", "metric", "core/metrics/z_metric.md"),
    ]
    assert [node.last_verified for node in impact] == [None, "2026-11-24"]


def test_source_impact_rejects_unregistered_source(tmp_path):
    _registry(tmp_path)

    with pytest.raises(ValueError, match="'src-unknown' is not registered"):
        source_impact(load_graph(tmp_path), "src-unknown")


def test_source_impact_cli_reports_affected_nodes_as_json(tmp_path, monkeypatch, capsys):
    _registry(tmp_path)
    _write_node(
        tmp_path,
        "core/metrics/fcr.md",
        "## Source\n`src-known`\n",
        last_verified="2026-11-24",
    )
    import spa.kg.loader

    monkeypatch.setattr(spa.kg.loader, "KG_ROOT", tmp_path)

    assert main(["kg", "source-impact", "src-known", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "source_id": "src-known",
        "node_count": 1,
        "nodes": [
            {
                "id": "fcr",
                "type": "metric",
                "last_verified": "2026-11-24",
                "path": "core/metrics/fcr.md",
            }
        ],
    }


def test_live_source_backed_nodes_cite_registered_sources():
    graph = load_graph(KG_ROOT)
    report = audit_provenance(graph)
    required_paths = {
        node.path.relative_to(graph.root).as_posix()
        for node in graph.nodes.values()
        if node.type in SOURCE_BACKED_TYPES
    }

    assert required_paths
    assert not (required_paths & set(report.missing_citations))
    assert {"vendor", "dimension-value"} <= set(report.total_by_type)


def test_reviewed_metric_claim_uses_the_expected_data_sources():
    graph = load_graph(KG_ROOT)
    node = graph.require("fcr_rate", "metric")
    source_section = re.search(r"(?ms)^## Source\s*\n(.*?)(?=^##\s|\Z)", node.body)

    assert source_section is not None
    cited_sources = set(re.findall(r"`(src-[a-z0-9]+(?:-[a-z0-9]+)*)`", source_section.group(1)))
    assert {"src-generator", "src-profiling"} <= cited_sources
