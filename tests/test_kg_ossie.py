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
    import_ossie_relationship_drafts,
)
from spa.kg.review import approve, check_draft, find_draft, render, stage
from spa.kg.validate import check_node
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


def test_export_uses_alternate_unique_keys_for_relationship_cardinality() -> None:
    contacts = _node(
        "contacts",
        "table",
        {
            "alias": "c",
            "grain": "one row per contact_id",
            "columns": {"contact_id": "Contact key", "email": "Email address"},
            "joins": [{"table": "people", "condition": "c.email = p.email"}],
        },
    )
    people = _node(
        "people",
        "table",
        {
            "alias": "p",
            "grain": "one row per person_id",
            "unique_keys": [["email"]],
            "columns": {"person_id": "Person key", "email": "Email address"},
            "joins": [],
        },
    )

    document, warnings = build_ossie_document(
        Graph(root=Path("."), nodes={"contacts": contacts, "people": people})
    )

    people_dataset = next(item for item in document["datasets"] if item["name"] == "people")
    assert people_dataset["unique_keys"] == [["email"]]
    assert document["relationships"][0]["cardinality"] == "ManyToOne"
    assert warnings == []


def test_export_normalizes_grain_key_case_to_declared_columns() -> None:
    table = _node(
        "contacts",
        "table",
        {
            "grain": "one row per CONTACT_ID",
            "columns": {"contact_id": "Contact key"},
            "joins": [],
        },
    )

    document, warnings = build_ossie_document(Graph(root=Path("."), nodes={"contacts": table}))

    assert document["datasets"][0]["primary_key"] == ["contact_id"]
    assert warnings == []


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


def test_import_preserves_case_insensitive_alternate_unique_keys(tmp_path: Path) -> None:
    model = _ossie_model()
    model["datasets"][0]["fields"].append({"name": "email", "expression": {"sql": "email"}})
    model["datasets"][0]["unique_keys"] = [["EMAIL"]]
    source = tmp_path / "model.yaml"
    source.write_text(yaml.safe_dump(model), encoding="utf-8")

    result = import_ossie_drafts(source, tmp_path / "knowledge_graph")

    assert result["staged_count"] == 2
    table = find_draft("contacts", tmp_path / "knowledge_graph")
    assert table.node_meta()["unique_keys"] == [["email"]]
    assert check_draft(table, tmp_path / "knowledge_graph") == []


def test_import_rejects_repeated_fields_in_unique_key_before_staging(tmp_path: Path) -> None:
    model = _ossie_model()
    model["datasets"][0]["fields"].append({"name": "email", "expression": {"sql": "email"}})
    model["datasets"][0]["unique_keys"] = [["email", "EMAIL"]]
    source = tmp_path / "model.yaml"
    source.write_text(yaml.safe_dump(model), encoding="utf-8")
    root = tmp_path / "knowledge_graph"

    with pytest.raises(SpaError, match=r"unique_keys\[1\].*repeats"):
        import_ossie_drafts(source, root)
    assert not (root / "_staged").exists()


def test_import_reports_field_metadata_it_does_not_preserve(tmp_path: Path) -> None:
    model = _ossie_model()
    model["datasets"][0]["fields"][0]["datatype"] = "String"
    model["datasets"][0]["fields"][0]["extended_metadata"] = {"hidden": True}
    source = tmp_path / "model.yaml"
    source.write_text(yaml.safe_dump(model), encoding="utf-8")

    result = import_ossie_drafts(source, tmp_path / "knowledge_graph")

    warnings = "\n".join(result["warnings"])
    assert "field contact_id metadata was not mapped: datatype, extended_metadata" in warnings


@pytest.mark.parametrize(
    ("location", "extension", "message"),
    [
        (
            "model",
            [{"vendor_name": "Example", "data": {"x": 1}}],
            "model has an unsupported nonportable extension",
        ),
        (
            "dataset",
            [{"vendor_name": "Example", "data": {"source_hint": "private"}}],
            "dataset contacts has an unsupported nonportable extension",
        ),
        (
            "metric",
            [
                {"vendor_name": KGA_EXTENSION, "data": {"numerator": "count(*)"}},
                {"vendor_name": "Example", "data": {"x": 1}},
            ],
            "metric contact_count has an unsupported nonportable extension",
        ),
        (
            "dataset",
            [{"vendor_name": KGA_EXTENSION, "data": {"future_key": True}}],
            "dataset contacts has unsupported KGA extension keys future_key",
        ),
    ],
)
def test_import_rejects_extensions_it_cannot_preserve_before_staging(
    tmp_path: Path, location: str, extension: list[dict], message: str
) -> None:
    model = _ossie_model()
    if location == "model":
        model["nonportable_extensions"] = extension
    elif location == "dataset":
        model["datasets"][0]["nonportable_extensions"] = extension
    else:
        model["datasets"][0]["metrics"][0]["nonportable_extensions"] = extension
    source = tmp_path / "model.yaml"
    source.write_text(yaml.safe_dump(model), encoding="utf-8")
    root = tmp_path / "knowledge_graph"

    with pytest.raises(SpaError, match=message):
        import_ossie_drafts(source, root)

    assert not (root / "_staged").exists()


def test_import_removes_its_drafts_if_a_later_stage_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "model.yaml"
    source.write_text(yaml.safe_dump(_ossie_model()), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    original_stage = stage
    calls = 0

    def fail_second_stage(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated disk failure")
        return original_stage(*args, **kwargs)

    monkeypatch.setattr("spa.kg.review.stage", fail_second_stage)

    with pytest.raises(SpaError, match="drafts from this batch were removed"):
        import_ossie_drafts(source, root)

    assert calls == 2
    assert not list((root / "_staged").rglob("*.md"))


def test_import_rolls_back_before_propagating_unexpected_stage_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "model.yaml"
    source.write_text(yaml.safe_dump(_ossie_model()), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    original_stage = stage
    calls = 0

    def fail_second_stage(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("unexpected staging failure")
        return original_stage(*args, **kwargs)

    monkeypatch.setattr("spa.kg.review.stage", fail_second_stage)

    with pytest.raises(RuntimeError, match="unexpected staging failure"):
        import_ossie_drafts(source, root)

    assert calls == 2
    assert not list((root / "_staged").rglob("*.md"))


@pytest.mark.parametrize(
    ("unique_keys", "expected_severity"),
    [
        ([["email", 7]], "error"),
        ([["email"], ["email", 7]], "error"),
        ([["missing_column"]], "error"),
        ([], None),
    ],
)
def test_unique_key_validation_handles_malformed_and_empty_values(
    unique_keys: list, expected_severity: str | None
) -> None:
    table = _node(
        "contacts",
        "table",
        {"columns": {"email": "Email"}, "unique_keys": unique_keys},
    )
    issues = check_node(table, Graph(root=Path("."), nodes={"contacts": table}))
    unique_key_issues = [issue for issue in issues if "unique_keys" in issue.message]

    if expected_severity is None:
        assert unique_key_issues == []
    else:
        assert unique_key_issues
        assert all(issue.severity == expected_severity for issue in unique_key_issues)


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


def _approved_join_table(
    root: Path,
    node_id: str,
    alias: str,
    columns: dict[str, str],
    grain: str,
    joins: list[dict[str, str]] | None = None,
) -> None:
    path = root / "core" / "tables" / f"{node_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": node_id,
        "title": node_id.title(),
        "type": "table",
        "last_verified": "2026-12-31",
        "related": [],
        "full_name": f"warehouse.{node_id}",
        "alias": alias,
        "grain": grain,
        "date_column": "event_date",
        "columns": columns,
        "mandatory_filters": [],
        "known_literals": {},
        "joins": joins or [],
    }
    path.write_text(render(meta, "## Purpose\n\nSynthetic table fixture.\n"), encoding="utf-8")


def _relationship_model() -> dict:
    return {
        "version": OSSIE_VERSION,
        "name": "support",
        "datasets": [
            {
                "name": "contacts",
                "source": "warehouse.contacts",
                "fields": [
                    {"name": "contact_id", "expression": {"sql": "contact_id"}},
                    {"name": "agent_id", "expression": {"sql": "agent_id"}},
                ],
            },
            {
                "name": "agents",
                "source": "warehouse.agents",
                "fields": [
                    {"name": "agent_id", "expression": {"sql": "agent_id"}},
                ],
            },
        ],
        "relationships": [
            {
                "name": "contacts_to_agents",
                "from": "contacts",
                "to": "agents",
                "from_columns": ["agent_id"],
                "to_columns": ["agent_id"],
                "cardinality": "ManyToOne",
            }
        ],
    }


def test_relationship_import_stages_reviewed_join_after_tables_exist(tmp_path: Path) -> None:
    source = tmp_path / "relationship.yaml"
    source.write_text(yaml.safe_dump(_relationship_model()), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    _approved_join_table(
        root,
        "contacts",
        "c",
        {
            "contact_id": "Contact key",
            "agent_id": "Agent key",
            "event_date": "Event date",
        },
        "one row per contact_id",
    )
    _approved_join_table(
        root,
        "agents",
        "a",
        {"agent_id": "Agent key", "event_date": "Event date"},
        "one row per agent_id",
    )

    result = import_ossie_relationship_drafts(source, root)

    assert result["staged_count"] == 1
    assert result["relationship_count"] == 1
    assert result["new_join_count"] == 1
    assert "cardinality" in result["warnings"][0]
    draft = find_draft("contacts", root)
    assert draft.change_type == "update"
    assert check_draft(draft, root) == []
    assert draft.node_meta()["joins"] == [
        {"table": "agents", "condition": "c.agent_id = a.agent_id"}
    ]

    approve("contacts", root)
    graph = load_graph(root)
    assert graph.require("contacts", "table").get("joins") == draft.node_meta()["joins"]

    repeated = import_ossie_relationship_drafts(source, root)
    assert repeated["staged_count"] == 0
    assert repeated["already_present_count"] == 1

    reverse_model = _relationship_model()
    reverse_model["relationships"][0]["from"] = "agents"
    reverse_model["relationships"][0]["to"] = "contacts"
    reverse_source = tmp_path / "reverse-relationship.yaml"
    reverse_source.write_text(yaml.safe_dump(reverse_model), encoding="utf-8")
    reversed_existing = import_ossie_relationship_drafts(reverse_source, root)
    assert reversed_existing["staged_count"] == 0
    assert reversed_existing["already_present_count"] == 1


def test_relationship_import_rejects_unapproved_targets_without_staging(tmp_path: Path) -> None:
    source = tmp_path / "relationship.yaml"
    source.write_text(yaml.safe_dump(_relationship_model()), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    _approved_join_table(
        root,
        "contacts",
        "c",
        {
            "contact_id": "Contact key",
            "agent_id": "Agent key",
            "event_date": "Event date",
        },
        "one row per contact_id",
    )

    with pytest.raises(SpaError, match="agents.*approved in KGA"):
        import_ossie_relationship_drafts(source, root)
    assert not (root / "_staged").exists()


def test_relationship_import_stages_composite_equality_join(tmp_path: Path) -> None:
    source = tmp_path / "relationship.yaml"
    model = _relationship_model()
    model["relationships"][0]["from_columns"] = ["contact_id", "agent_id"]
    model["relationships"][0]["to_columns"] = ["contact_id", "agent_id"]
    model["datasets"][1]["fields"].insert(
        0, {"name": "contact_id", "expression": {"sql": "contact_id"}}
    )
    source.write_text(yaml.safe_dump(model), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    _approved_join_table(
        root,
        "contacts",
        "c",
        {
            "contact_id": "Contact key",
            "agent_id": "Agent key",
            "event_date": "Event date",
        },
        "one row per contact_id",
    )
    _approved_join_table(
        root,
        "agents",
        "a",
        {
            "contact_id": "Contact key",
            "agent_id": "Agent key",
            "event_date": "Event date",
        },
        "one row per agent_id",
    )

    result = import_ossie_relationship_drafts(source, root)

    assert result["new_join_count"] == 1
    assert find_draft("contacts", root).node_meta()["joins"] == [
        {
            "table": "agents",
            "condition": "c.contact_id = a.contact_id AND c.agent_id = a.agent_id",
        }
    ]


def test_relationship_import_detects_existing_join_on_reverse_table(tmp_path: Path) -> None:
    source = tmp_path / "relationship.yaml"
    source.write_text(yaml.safe_dump(_relationship_model()), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    _approved_join_table(
        root,
        "contacts",
        "c",
        {
            "contact_id": "Contact key",
            "agent_id": "Agent key",
            "event_date": "Event date",
        },
        "one row per contact_id",
    )
    _approved_join_table(
        root,
        "agents",
        "a",
        {"agent_id": "Agent key", "event_date": "Event date"},
        "one row per agent_id",
        joins=[{"table": "contacts", "condition": "a.agent_id = c.agent_id"}],
    )

    result = import_ossie_relationship_drafts(source, root)

    assert result["staged_count"] == 0
    assert result["already_present_count"] == 1
    assert not (root / "_staged").exists()


def test_relationship_import_refuses_an_existing_pending_table_update(tmp_path: Path) -> None:
    source = tmp_path / "relationship.yaml"
    source.write_text(yaml.safe_dump(_relationship_model()), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    _approved_join_table(
        root,
        "contacts",
        "c",
        {
            "contact_id": "Contact key",
            "agent_id": "Agent key",
            "event_date": "Event date",
        },
        "one row per contact_id",
    )
    _approved_join_table(
        root,
        "agents",
        "a",
        {"agent_id": "Agent key", "event_date": "Event date"},
        "one row per agent_id",
    )
    update = load_graph(root).require("contacts", "table")
    stage(
        dict(update.meta),
        update.body,
        update.path.relative_to(root).as_posix(),
        "update",
        "Existing independent review",
        root,
    )

    with pytest.raises(SpaError, match="table drafts are pending: contacts"):
        import_ossie_relationship_drafts(source, root)
    assert len(list((root / "_staged" / "tables").glob("*.md"))) == 1


@pytest.mark.parametrize(
    ("field_name", "error"),
    [
        ("missing_id", "undeclared simple field"),
        ("agent_id; DROP TABLE contacts", "unsafe field name"),
    ],
)
def test_relationship_import_rejects_invalid_fields_before_staging(
    tmp_path: Path, field_name: str, error: str
) -> None:
    source = tmp_path / "relationship.yaml"
    model = _relationship_model()
    model["relationships"][0]["from_columns"] = [field_name]
    source.write_text(yaml.safe_dump(model), encoding="utf-8")
    root = tmp_path / "knowledge_graph"
    _approved_join_table(
        root,
        "contacts",
        "c",
        {
            "contact_id": "Contact key",
            "agent_id": "Agent key",
            "event_date": "Event date",
        },
        "one row per contact_id",
    )
    _approved_join_table(
        root,
        "agents",
        "a",
        {"agent_id": "Agent key", "event_date": "Event date"},
        "one row per agent_id",
    )

    with pytest.raises(SpaError, match=error):
        import_ossie_relationship_drafts(source, root)
    assert not (root / "_staged").exists()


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
