"""Tests for TraceBench context benchmark export."""

from pathlib import Path

import pytest

from spa.util.tracebench_context import (
    build_context_case,
    load_evidence_need_graph_file,
    wrap_benchmark,
)

NEED_GRAPH = Path(__file__).parents[1] / "examples" / "tracebench" / "fcr-need-graph.json"


def test_build_context_case_preserves_evidence() -> None:
    raw = "noise\nmetric fcr_rate = 0.42\nnoise\nchannel: chat\n"
    case = build_context_case(
        "kga-sql-1",
        raw,
        ["fcr_rate", "channel: chat"],
    )
    assert case["strategies"]["log-dedupe"]["calls"]
    joined = "\n".join(case["strategies"]["log-dedupe"]["calls"])
    assert "fcr_rate" in joined and "channel: chat" in joined


def test_build_context_case_requires_evidence_markers() -> None:
    with pytest.raises(ValueError, match="required_evidence"):
        build_context_case("missing-evidence", "raw output", [])
    with pytest.raises(ValueError, match="required_evidence"):
        build_context_case("empty-marker", "raw output", [""])
    with pytest.raises(ValueError, match="dropped required evidence"):
        build_context_case("missing-marker", "raw output", ["absent marker"])


def test_build_context_case_requires_distinct_strategy_names() -> None:
    with pytest.raises(ValueError, match="must differ"):
        build_context_case(
            "same-strategy", "A", ["A"], baseline="same", dedupe_strategy_name="same"
        )


def test_wrap_benchmark_schema() -> None:
    case = build_context_case("a", "full line", ["full"])
    bench = wrap_benchmark("kga-export-v1", [case])
    assert bench["schema_version"] == 1
    assert bench["id"] == "kga-export-v1"
    assert len(bench["cases"]) == 1


def test_build_context_case_attaches_need_graph() -> None:
    raw = "PartnerB vendor\nfcr_rate: 0.42\nchannel: chat\n"
    graph = load_evidence_need_graph_file(NEED_GRAPH)
    case = build_context_case(
        "kga-sql-1",
        raw,
        ["fcr_rate", "channel: chat", "PartnerB"],
        evidence_need_graph=graph,
    )
    assert case["evidence_need_graph"]["nodes"]
    assert case["minimum_need_graph_recall"]["log-dedupe"] == 1.0


def test_need_graph_rejects_unknown_parent() -> None:
    with pytest.raises(ValueError, match="unknown parent"):
        build_context_case(
            "x",
            "marker a present",
            ["a"],
            evidence_need_graph={
                "schema_version": 1,
                "nodes": [{"id": "child", "requires": ["missing"], "markers": ["a"]}],
            },
        )


@pytest.mark.parametrize(
    "nodes, message",
    [
        ([{"id": "a", "requires": ["a"], "markers": ["A"]}], "cannot require itself"),
        (
            [
                {"id": "a", "requires": ["b"], "markers": ["A"]},
                {"id": "b", "requires": ["a"], "markers": ["B"]},
            ],
            "dependency cycle",
        ),
        (
            [
                {"id": "a", "requires": ["b", "b"], "markers": ["A"]},
                {"id": "b", "requires": [], "markers": ["B"]},
            ],
            "duplicate requirements",
        ),
    ],
)
def test_need_graph_rejects_cycles_self_edges_and_duplicate_edges(nodes, message) -> None:
    with pytest.raises(ValueError, match=message):
        build_context_case(
            "x",
            "A B",
            ["A"],
            evidence_need_graph={"schema_version": 1, "nodes": nodes},
        )
