from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from spa.errors import SpaError
from spa.kg.loader import Graph, Node, load_graph
from spa.kg.ossie import OSSIE_VERSION, build_ossie_document, export_ossie
from spa.paths import KG_ROOT


def _node(node_id: str, kind: str, meta: dict, body: str = "") -> Node:
    return Node(node_id, kind, Path(f"{node_id}.md"), meta, body)


def test_exports_project_graph_with_kga_policy_extensions(tmp_path: Path) -> None:
    graph = load_graph(KG_ROOT)
    document, warnings = build_ossie_document(graph)

    assert warnings == []
    assert document["version"] == OSSIE_VERSION
    assert len(document["datasets"]) == len(graph.of_type("table"))
    assert sum(len(d.get("metrics", [])) for d in document["datasets"]) == len(
        graph.of_type("metric")
    )

    table = graph.require("contacts", "table")
    dataset = next(item for item in document["datasets"] if item["name"] == "contacts")
    assert dataset["source"] == table.get("full_name")
    assert dataset["nonportable_extensions"][0]["data"]["mandatory_filters"] == table.get(
        "mandatory_filters"
    )

    metric = next(
        item
        for item in next(d for d in document["datasets"] if d["name"] == "contacts").get(
            "metrics", []
        )
        if item["name"] == "fcr_rate"
    )
    assert "contacts." not in metric["expression"]["sql"]
    assert metric["nonportable_extensions"][0]["data"]["numerator"]

    output = tmp_path / "service.ossie.yaml"
    summary = export_ossie(graph, output)
    parsed = yaml.safe_load(output.read_text(encoding="utf-8"))
    assert parsed == document
    assert summary["dataset_count"] == len(document["datasets"])
    assert summary["metric_count"] == len(graph.of_type("metric"))
    assert os.stat(output).st_mode & 0o777 == 0o600


def test_export_does_not_overwrite_existing_target(tmp_path: Path) -> None:
    graph = Graph(root=tmp_path)
    graph.nodes["orders"] = _node(
        "orders", "table", {"columns": {"order_id": "Order identifier"}, "grain": "one row per order_id"}
    )
    output = tmp_path / "existing.yaml"
    output.write_text("keep this\n", encoding="utf-8")

    with pytest.raises(SpaError, match="already exists"):
        export_ossie(graph, output)
    assert output.read_text(encoding="utf-8") == "keep this\n"


def test_export_refuses_symlink_target(tmp_path: Path) -> None:
    graph = Graph(root=tmp_path)
    graph.nodes["orders"] = _node("orders", "table", {"columns": {"order_id": "ID"}})
    destination = tmp_path / "destination.yaml"
    destination.write_text("protected\n", encoding="utf-8")
    link = tmp_path / "link.yaml"
    link.symlink_to(destination)

    with pytest.raises(SpaError):
        export_ossie(graph, link)
    assert destination.read_text(encoding="utf-8") == "protected\n"


def test_unsupported_join_is_warned_and_preserved_in_extension() -> None:
    source = _node(
        "events",
        "table",
        {
            "alias": "e",
            "columns": {"actor_id": "Actor identifier"},
            "joins": [{"table": "actors", "condition": "e.actor_id > a.actor_id"}],
        },
    )
    target = _node(
        "actors",
        "table",
        {"alias": "a", "columns": {"actor_id": "Actor identifier"}, "grain": "one row per actor_id"},
    )
    graph = Graph(root=Path("."), nodes={source.id: source, target.id: target})

    document, warnings = build_ossie_document(graph)
    assert document["relationships"] == []
    assert warnings
    ext = next(item for item in document["datasets"] if item["name"] == "events")[
        "nonportable_extensions"
    ][0]["data"]
    assert ext["joins"] == source.get("joins")


def test_export_rejects_graph_errors_and_empty_graph() -> None:
    graph = Graph(root=Path("."), errors=[(Path("bad.md"), "broken")])
    with pytest.raises(SpaError, match="invalid"):
        build_ossie_document(graph)
    with pytest.raises(SpaError, match="empty graph"):
        build_ossie_document(Graph(root=Path(".")))
