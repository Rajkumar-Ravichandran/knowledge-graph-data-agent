"""Build TraceBench context-benchmark cases from warehouse tool output."""

from __future__ import annotations

from typing import Any

from spa.util.tool_output_compress import compress_tool_output_calls, evidence_recall


def build_context_case(
    case_id: str,
    full_text: str,
    required_evidence: list[str],
    *,
    baseline: str = "full-output",
    dedupe_strategy_name: str = "log-dedupe",
) -> dict[str, Any]:
    if not case_id.strip():
        raise ValueError("case_id is required")
    if not required_evidence:
        raise ValueError("required_evidence must be non-empty")
    dedupe_calls = compress_tool_output_calls(full_text, required_evidence)
    joined = "\n".join(dedupe_calls)
    if evidence_recall(joined, required_evidence) < 1.0:
        raise ValueError("log-dedupe strategy dropped required evidence; widen phrases or fix input")
    return {
        "id": case_id,
        "baseline": baseline,
        "required_evidence": list(required_evidence),
        "minimum_evidence_recall": {dedupe_strategy_name: 1.0},
        "strategies": {
            baseline: {"calls": [full_text]},
            dedupe_strategy_name: {"calls": dedupe_calls},
        },
    }


def wrap_benchmark(benchmark_id: str, cases: list[dict[str, Any]]) -> dict[str, Any]:
    if not cases:
        raise ValueError("cases must be non-empty")
    strategy_names = set(cases[0]["strategies"])
    for case in cases[1:]:
        if set(case["strategies"]) != strategy_names:
            raise ValueError("all cases must define the same strategy names")
    return {"schema_version": 1, "id": benchmark_id, "cases": cases}