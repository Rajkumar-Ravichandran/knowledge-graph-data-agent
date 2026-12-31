from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from spa.errors import SpaError
from spa.kg.loader import Graph, Node, load_graph
from spa.kg.ossie import (
    KGA_EXTENSION,
    OSSIE_VERSION,
    build_ossie_document,
    export_ossie,
    import_ossie_drafts,
)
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
        "orders",
        "table",
        {"columns": {"order_id": "Order identifier"}, "grain": "one row per order_id"},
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


def _ossie_model() -> dict:
    return {
        "version": OSSIE_VERSION,
        "name": "support",
        "datasets": [
            {
                "name": "contacts",
                "source": "warehouse.contacts",
                "description": "Support contacts",
                "primary_key": ["contact_id"],
                "fields": [
                    {
                        "name": "contact_id",
                        "expression": {"sql": "contact_id"},
                        "description": "Contact key",
                    },
                    {
                        "name": "contact_date",
                        "expression": {"sql": "contact_date"},
                        "dimension": {"is_time": True},
                    },
                ],
                "metrics": [
                    {
                        "name": "contact_count",
                        "expression": {"sql": "COUNT(*)"},
                        "description": "Contact count",
                        "nonportable_extensions": [
                            {
                                "vendor_name": KGA_EXTENSION,
                                "data": {"numerator": "COUNT(*)", "unit": "count"},
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_import_stages_supported_tables_and_kga_metrics(tmp_path: Path) -> None:
    source = tmp_path / "model.yaml"
    source.write_text(yaml.safe_dump(_ossie_model()), encoding="utf-8")
    kg_root = tmp_path / "knowledge_graph"

    result = import_ossie_drafts(source, kg_root)

    assert result["staged_count"] == 2
    table = (kg_root / "_staged/tables/contacts.md").read_text(encoding="utf-8")
    metric = (kg_root / "_staged/metrics/contact_count.md").read_text(encoding="utf-8")
    assert "target_node: core/tables/contacts.md" in table
    assert "date_column: contact_date" in table
    assert "target_node: core/metrics/contact_count.md" in metric
    assert "numerator: COUNT(*)" in metric
    assert "## Caveats" in table and "## Caveats" in metric


def test_exported_model_imports_into_review_drafts(tmp_path: Path) -> None:
    table = _node(
        "orders",
        "table",
        {
            "full_name": "warehouse.orders",
            "alias": "o",
            "grain": "one row per order_id",
            "columns": {
                "order_id": "Order key",
                "amount": "Order amount",
                "is_test": "Synthetic test row",
            },
            "mandatory_filters": [{"column": "is_test", "sql": "o.is_test = FALSE"}],
            "known_literals": {},
            "joins": [],
        },
        "## Purpose\n\nOrders.\n\n## Caveats\n\nReview test filter.\n",
    )
    metric = _node(
        "order_count",
        "metric",
        {
            "table": "orders",
            "numerator": "COUNT(*)",
            "unit": "count",
            "valid_range": [0, 1000000],
        },
        "## Definition\n\nNumber of orders.\n\n## Caveats\n\nNone.\n",
    )
    output = tmp_path / "orders.ossie.yaml"
    export_ossie(Graph(root=tmp_path, nodes={"orders": table, "order_count": metric}), output)

    result = import_ossie_drafts(output, tmp_path / "knowledge_graph")

    assert result["staged_count"] == 2
    imported_table = (tmp_path / "knowledge_graph/_staged/tables/orders.md").read_text()
    imported_metric = (tmp_path / "knowledge_graph/_staged/metrics/order_count.md").read_text()
    assert "mandatory_filters:" in imported_table
    assert "numerator: COUNT(*)" in imported_metric
    assert "valid_range:" in imported_metric


def test_import_rejects_computed_fields_before_staging_anything(tmp_path: Path) -> None:
    model = _ossie_model()
    model["datasets"][0]["fields"][1]["expression"]["sql"] = "CAST(contact_date AS DATE)"
    source = tmp_path / "computed.yaml"
    source.write_text(yaml.safe_dump(model), encoding="utf-8")
    kg_root = tmp_path / "knowledge_graph"

    with pytest.raises(SpaError, match="computed or invalid field"):
        import_ossie_drafts(source, kg_root)
    assert not (kg_root / "_staged").exists()


def test_import_rejects_duplicate_yaml_keys(tmp_path: Path) -> None:
    source = tmp_path / "duplicate.yaml"
    source.write_text(
        f"version: {OSSIE_VERSION}\nname: one\nname: two\ndatasets: [{{name: t, source: t}}]\n",
        encoding="utf-8",
    )

    with pytest.raises(SpaError, match="duplicate key"):
        import_ossie_drafts(source, tmp_path / "knowledge_graph")


def test_import_warns_that_relationships_need_manual_review(tmp_path: Path) -> None:
    model = _ossie_model()
    model["datasets"][0]["metrics"] = []
    model["relationships"] = [
        {
            "name": "contacts_to_agents",
            "from": "contacts",
            "to": "agents",
            "from_columns": ["agent_id"],
            "to_columns": ["agent_id"],
        }
    ]
    source = tmp_path / "relationship.yaml"
    source.write_text(yaml.safe_dump(model), encoding="utf-8")

    result = import_ossie_drafts(source, tmp_path / "knowledge_graph")

    assert result["staged_count"] == 1
    assert "1 relationship(s) were not staged" in result["warnings"][0]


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
        {
            "alias": "a",
            "columns": {"actor_id": "Actor identifier"},
            "grain": "one row per actor_id",
        },
    )
    graph = Graph(root=Path("."), nodes={source.id: source, target.id: target})

    document, warnings = build_ossie_document(graph)
    assert document["relationships"] == []
    assert warnings
    ext = next(item for item in document["datasets"] if item["name"] == "events")[
        "nonportable_extensions"
    ][0]["data"]
    assert ext["joins"] == source.get("joins")


def test_composite_grain_and_join_are_exported_as_one_relationship() -> None:
    order_lines = _node(
        "order_lines",
        "table",
        {
            "alias": "ol",
            "columns": {
                "order_id": "Order identifier",
                "line_number": "Line number",
                "sku": "Product identifier",
                "region": "Sales region",
            },
            "grain": "one row per order_id and line_number",
            "joins": [
                {
                    "table": "products",
                    "condition": "ol.sku = p.sku AND ol.region = p.region",
                }
            ],
        },
    )
    products = _node(
        "products",
        "table",
        {
            "alias": "p",
            "columns": {"sku": "Product identifier", "region": "Sales region"},
            "grain": "one row per sku, region",
            "joins": [
                {
                    "table": "order_lines",
                    "condition": "p.region = ol.region AND p.sku = ol.sku",
                }
            ],
        },
    )
    graph = Graph(root=Path("."), nodes={order_lines.id: order_lines, products.id: products})

    document, warnings = build_ossie_document(graph)

    assert warnings == []
    order_dataset = next(item for item in document["datasets"] if item["name"] == "order_lines")
    product_dataset = next(item for item in document["datasets"] if item["name"] == "products")
    assert order_dataset["primary_key"] == ["order_id", "line_number"]
    assert product_dataset["primary_key"] == ["sku", "region"]
    assert document["relationships"] == [
        {
            "name": "order_lines_region_sku_to_products_region_sku",
            "from": "order_lines",
            "to": "products",
            "from_columns": ["region", "sku"],
            "to_columns": ["region", "sku"],
            "cardinality": "ManyToOne",
        }
    ]


def test_export_rejects_graph_errors_and_empty_graph() -> None:
    graph = Graph(root=Path("."), errors=[(Path("bad.md"), "broken")])
    with pytest.raises(SpaError, match="invalid"):
        build_ossie_document(graph)
    with pytest.raises(SpaError, match="empty graph"):
        build_ossie_document(Graph(root=Path(".")))
