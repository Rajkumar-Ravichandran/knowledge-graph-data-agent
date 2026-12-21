"""Build TraceBench context-benchmark cases from warehouse tool output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from spa.util.tool_output_compress import compress_tool_output_calls, evidence_recall


def normalize_evidence_need_graph(value: dict[str, Any]) -> dict[str, Any]:
    """Validate TraceBench evidence_need_graph shape before export."""
    if type(value.get("schema_version")) is not int or value["schema_version"] != 1:
        raise ValueError("evidence_need_graph schema_version must be 1")
    nodes_in = value.get("nodes")
    if not isinstance(nodes_in, list) or not nodes_in:
        raise ValueError("evidence_need_graph nodes must be a non-empty array")
    nodes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, node in enumerate(nodes_in, start=1):
        if not isinstance(node, dict):
            raise ValueError(f"evidence_need_graph node {index} must be an object")
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError(f"evidence_need_graph node {index} id required")
        if node_id in seen:
            raise ValueError(f"duplicate need graph node id {node_id!r}")
        seen.add(node_id)
        requires = node.get("requires", [])
        if not isinstance(requires, list) or any(not isinstance(item, str) for item in requires):
            raise ValueError(f"evidence_need_graph node {node_id!r} requires must be string array")
        markers = node.get("markers")
        if (
            not isinstance(markers, list)
            or not markers
            or any(not isinstance(item, str) or not item.strip() for item in markers)
        ):
            raise ValueError(
                f"evidence_need_graph node {node_id!r} markers must be non-empty strings"
            )
        nodes.append({"id": node_id, "requires": requires, "markers": markers})
    ids = {node["id"] for node in nodes}
    for node in nodes:
        if len(set(node["requires"])) != len(node["requires"]):
            raise ValueError(f"need graph node {node['id']!r} has duplicate requirements")
        for parent in node["requires"]:
            if parent not in ids:
                raise ValueError(
                    f"need graph node {node['id']!r} requires unknown parent {parent!r}"
                )
            if parent == node["id"]:
                raise ValueError(f"need graph node {node['id']!r} cannot require itself")

    dependencies = {node["id"]: set(node["requires"]) for node in nodes}
    resolved: set[str] = set()
    while dependencies:
        ready = {node_id for node_id, parents in dependencies.items() if parents <= resolved}
        if not ready:
            raise ValueError("need graph contains a dependency cycle")
        resolved.update(ready)
        for node_id in ready:
            del dependencies[node_id]
    return {"schema_version": 1, "nodes": nodes}


def load_evidence_need_graph_file(path: Path) -> dict[str, Any]:
    import json

    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return normalize_evidence_need_graph({"schema_version": 1, "nodes": raw})
    if isinstance(raw, dict):
        return normalize_evidence_need_graph(raw)
    raise ValueError("need graph file must be a JSON object or nodes array")


def build_context_case(
    case_id: str,
    full_text: str,
    required_evidence: list[str],
    *,
    baseline: str = "full-output",
    dedupe_strategy_name: str = "log-dedupe",
    evidence_need_graph: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("case_id is required")
    if not isinstance(required_evidence, list) or not required_evidence:
        raise ValueError("required_evidence must be a non-empty list")
    if not isinstance(baseline, str) or not baseline.strip():
        raise ValueError("baseline strategy name is required")
    if not isinstance(dedupe_strategy_name, str) or not dedupe_strategy_name.strip():
        raise ValueError("dedupe strategy name is required")
    if baseline == dedupe_strategy_name:
        raise ValueError("baseline and dedupe strategy names must differ")
    dedupe_calls = compress_tool_output_calls(full_text, required_evidence)
    joined = "\n".join(dedupe_calls)
    if evidence_recall(joined, required_evidence) < 1.0:
        raise ValueError(
            "log-dedupe strategy dropped required evidence; widen phrases or fix input"
        )
    case: dict[str, Any] = {
        "id": case_id,
        "baseline": baseline,
        "required_evidence": list(required_evidence),
        "minimum_evidence_recall": {dedupe_strategy_name: 1.0},
        "strategies": {
            baseline: {"calls": [full_text]},
            dedupe_strategy_name: {"calls": dedupe_calls},
        },
    }
    if evidence_need_graph is not None:
        case["evidence_need_graph"] = normalize_evidence_need_graph(evidence_need_graph)
        case["minimum_need_graph_recall"] = {dedupe_strategy_name: 1.0}
    return case


def wrap_benchmark(benchmark_id: str, cases: list[dict[str, Any]]) -> dict[str, Any]:
    if not cases:
        raise ValueError("cases must be non-empty")
    strategy_names = set(cases[0]["strategies"])
    for case in cases[1:]:
        if set(case["strategies"]) != strategy_names:
            raise ValueError("all cases must define the same strategy names")
    return {"schema_version": 1, "id": benchmark_id, "cases": cases}
