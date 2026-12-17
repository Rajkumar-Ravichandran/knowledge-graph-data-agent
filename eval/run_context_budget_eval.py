"""Score deterministic context packing against hand-labeled graph retrieval targets."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from mcp_server.context_pack import OPTIONAL_SECTIONS, budget_metric_context
from mcp_server.kgstore import MarkdownStore, default_kg_root

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_GOLDEN = EVAL_DIR / "context_budget_golden.json"
CORE_SECTIONS = ("metric", "table", "sql_template", "incidents", "quirks")


def _load_cases(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or set(data) != {"schema_version", "description", "labeling_rule", "cases"}
        or data.get("schema_version") != 1
    ):
        raise ValueError("golden file must use schema_version 1 and the documented fields")
    if not all(
        isinstance(data.get(key), str) and data[key].strip()
        for key in ("description", "labeling_rule")
    ):
        raise ValueError("golden file needs a description and labeling_rule")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("golden file must contain at least one case")
    seen: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ValueError(f"cases[{index}] must be an object")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise ValueError(f"cases[{index}] needs a unique non-empty id")
        seen.add(case_id)
        if set(case) != {"id", "metric", "query", "labeling_note", "relevant"}:
            raise ValueError(
                f"{case_id}: expected id, metric, query, labeling_note, and relevant fields"
            )
        if not isinstance(case.get("metric"), str) or not isinstance(case.get("query"), str):
            raise ValueError(f"{case_id}: metric and query must be strings")
        if not isinstance(case.get("labeling_note"), str) or not case["labeling_note"].strip():
            raise ValueError(f"{case_id}: labeling_note is required")
        relevant = case.get("relevant")
        if not isinstance(relevant, dict) or not relevant or set(relevant) - set(OPTIONAL_SECTIONS):
            raise ValueError(f"{case_id}: relevant must map optional section names to ids")
        seen_relevant: set[tuple[str, str]] = set()
        for section, ids in relevant.items():
            if not isinstance(ids, list) or not all(isinstance(node_id, str) for node_id in ids):
                raise ValueError(f"{case_id}: relevant.{section} must be a list of string ids")
            section_ids = {(section, node_id) for node_id in ids}
            if len(section_ids) != len(ids) or seen_relevant & section_ids:
                raise ValueError(f"{case_id}: relevant ids must be unique within each section")
            seen_relevant.update(section_ids)
        if not seen_relevant:
            raise ValueError(f"{case_id}: relevant must label at least one target node")
    return cases


def _ids(items: list[Any]) -> set[str]:
    return {str(item.get("id", "")) if isinstance(item, dict) else str(item) for item in items}


def _score_case(store: MarkdownStore, case: dict[str, Any], ratio: float) -> dict[str, Any]:
    context = store.metric_context(case["metric"])
    full_chars = len(json.dumps(context, indent=1, default=str))
    budget = max(256, int(full_chars * ratio))
    packed = budget_metric_context(context, max_chars=budget, query=case["query"])
    failures: list[str] = []
    if "error" in packed:
        return {"id": case["id"], "error": packed["error"], "checks": ["pack returned error"]}

    for key in CORE_SECTIONS:
        if packed.get(key) != context.get(key):
            failures.append(f"required section changed: {key}")

    actual_size = len(json.dumps(packed, indent=1, default=str))
    if actual_size > budget or packed.get("budget", {}).get("used_chars") != actual_size:
        failures.append("rendered size does not match the reported size or exceeds the budget")

    relevant = case["relevant"]
    total_gold = sum(len(ids) for ids in relevant.values())
    true_positives = 0
    included_count = 0
    deferred_count = 0
    unresolved_deferred: list[str] = []
    for section in OPTIONAL_SECTIONS:
        included = _ids(packed.get(section, []))
        deferred = _ids(packed.get("deferred", {}).get(section, []))
        original = _ids(context.get(section, []))
        if included & deferred or included | deferred != original:
            failures.append(f"included and deferred ids do not partition {section}")
        expected = set(relevant.get(section, []))
        if not expected <= original:
            failures.append(f"gold labels include unknown ids in {section}")
        true_positives += len(included & expected)
        included_count += len(included)
        deferred_count += len(deferred)
        unresolved_deferred.extend(
            f"{section}.{node_id}" for node_id in deferred if store.get(node_id) is None
        )

    if unresolved_deferred:
        failures.append("deferred ids cannot be retrieved: " + ", ".join(unresolved_deferred))

    precision = true_positives / included_count if included_count else 0.0
    recall = true_positives / total_gold if total_gold else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "id": case["id"],
        "metric": case["metric"],
        "query": case["query"],
        "full_chars": full_chars,
        "budget_chars": budget,
        "used_chars": actual_size,
        "reduction_pct": round((1 - actual_size / full_chars) * 100, 1) if full_chars else 0.0,
        "relevant_precision": round(precision, 3),
        "relevant_recall": round(recall, 3),
        "relevant_f1": round(f1, 3),
        "relevant_found": true_positives,
        "relevant_total": total_gold,
        "included_nodes": included_count,
        "deferred_nodes": deferred_count,
        "checks": failures,
    }


def evaluate(cases: list[dict[str, Any]], store: MarkdownStore, ratio: float) -> dict[str, Any]:
    results = [_score_case(store, case, ratio) for case in cases]
    scored = [case for case in results if "relevant_f1" in case]
    count = len(scored)
    summary = {
        "cases": len(results),
        "passed_invariants": sum(not case["checks"] for case in results),
        "macro_relevant_precision": round(sum(c["relevant_precision"] for c in scored) / count, 3)
        if count
        else 0.0,
        "macro_relevant_recall": round(sum(c["relevant_recall"] for c in scored) / count, 3)
        if count
        else 0.0,
        "macro_relevant_f1": round(sum(c["relevant_f1"] for c in scored) / count, 3)
        if count
        else 0.0,
        "mean_payload_reduction_pct": round(sum(c["reduction_pct"] for c in scored) / count, 1)
        if count
        else 0.0,
        "all_invariants_pass": len(scored) == len(results)
        and all(not case["checks"] for case in results),
    }
    return {"summary": summary, "cases": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN)
    parser.add_argument("--kg-root", type=Path, default=default_kg_root())
    parser.add_argument("--budget-ratio", type=float, default=0.7)
    args = parser.parse_args(argv)
    if not 0 < args.budget_ratio <= 1:
        parser.error("--budget-ratio must be greater than 0 and at most 1")
    try:
        report = evaluate(_load_cases(args.golden), MarkdownStore(args.kg_root), args.budget_ratio)
    except (OSError, ValueError, json.JSONDecodeError, KeyError) as exc:
        print(f"context budget evaluation failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["summary"]["all_invariants_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
