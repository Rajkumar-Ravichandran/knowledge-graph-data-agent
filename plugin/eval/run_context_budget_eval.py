"""Score deterministic context packing against hand-labeled graph retrieval targets."""

from __future__ import annotations

import argparse
import json
import math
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
    packs = {
        "query_aware": budget_metric_context(context, max_chars=budget, query=case["query"]),
        "query_agnostic": budget_metric_context(context, max_chars=budget),
    }
    failures: list[str] = []
    errors = {name: pack["error"] for name, pack in packs.items() if "error" in pack}
    if errors:
        if len(errors) == len(packs) and all(
            message == "required metric context and deferred-node references exceed max_chars"
            for message in errors.values()
        ):
            return {
                "id": case["id"],
                "metric": case["metric"],
                "query": case["query"],
                "status": "budget_infeasible",
                "budget_chars": budget,
                "minimum_chars": max(pack["minimum_chars"] for pack in packs.values()),
                "checks": [],
            }
        return {
            "id": case["id"],
            "status": "error",
            "errors": errors,
            "checks": [f"unexpected pack error: {name}" for name in errors],
        }

    for name, packed in packs.items():
        for key in CORE_SECTIONS:
            if packed.get(key) != context.get(key):
                failures.append(f"{name} required section changed: {key}")

        actual_size = len(json.dumps(packed, indent=1, default=str))
        if actual_size > budget or packed.get("budget", {}).get("used_chars") != actual_size:
            failures.append(f"{name} size mismatch or budget exceeded")

    relevant = case["relevant"]
    total_gold = sum(len(ids) for ids in relevant.values())
    counts = {name: {"true_positives": 0, "included": 0, "deferred": 0} for name in packs}
    for section in OPTIONAL_SECTIONS:
        original = _ids(context.get(section, []))
        expected = set(relevant.get(section, []))
        if not expected <= original:
            failures.append(f"gold labels include unknown ids in {section}")
        for name, packed in packs.items():
            included = _ids(packed.get(section, []))
            deferred = _ids(packed.get("deferred", {}).get(section, []))
            if included & deferred or included | deferred != original:
                failures.append(f"{name} included and deferred ids do not partition {section}")
            counts[name]["true_positives"] += len(included & expected)
            counts[name]["included"] += len(included)
            counts[name]["deferred"] += len(deferred)
            unresolved = [node_id for node_id in deferred if store.get(node_id) is None]
            if unresolved:
                failures.append(
                    f"{name} deferred ids cannot be retrieved in {section}: "
                    + ", ".join(unresolved)
                )

    scores = {}
    for name, values in counts.items():
        precision = values["true_positives"] / values["included"] if values["included"] else 0.0
        recall = values["true_positives"] / total_gold if total_gold else 1.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        scores[name] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "found": values["true_positives"],
            "included": values["included"],
            "deferred": values["deferred"],
        }

    aware = scores["query_aware"]
    agnostic = scores["query_agnostic"]
    aware_chars = len(json.dumps(packs["query_aware"], indent=1, default=str))
    agnostic_chars = len(json.dumps(packs["query_agnostic"], indent=1, default=str))
    result = {
        "id": case["id"],
        "metric": case["metric"],
        "query": case["query"],
        "full_chars": full_chars,
        "budget_chars": budget,
        "used_chars": aware_chars,
        "query_agnostic_used_chars": agnostic_chars,
        "reduction_pct": round((1 - aware_chars / full_chars) * 100, 1) if full_chars else 0.0,
        "query_agnostic_reduction_pct": (
            round((1 - agnostic_chars / full_chars) * 100, 1) if full_chars else 0.0
        ),
        "relevant_precision": round(aware["precision"], 3),
        "relevant_recall": round(aware["recall"], 3),
        "relevant_f1": round(aware["f1"], 3),
        "query_agnostic_precision": round(agnostic["precision"], 3),
        "query_agnostic_recall": round(agnostic["recall"], 3),
        "query_agnostic_f1": round(agnostic["f1"], 3),
        "query_aware_f1_delta": round(aware["f1"] - agnostic["f1"], 3),
        "relevant_found": aware["found"],
        "relevant_total": total_gold,
        "included_nodes": aware["included"],
        "deferred_nodes": aware["deferred"],
    }
    return {**result, "checks": failures}


def evaluate(cases: list[dict[str, Any]], store: MarkdownStore, ratio: float) -> dict[str, Any]:
    results = [_score_case(store, case, ratio) for case in cases]
    scored = [case for case in results if "relevant_f1" in case]
    infeasible = [case for case in results if case.get("status") == "budget_infeasible"]
    invalid = [case for case in results if case.get("status") == "error"]
    count = len(scored)
    by_metric = {}
    for metric in sorted({case["metric"] for case in results if "metric" in case}):
        metric_cases = [case for case in results if case.get("metric") == metric]
        metric_scored = [case for case in metric_cases if "relevant_f1" in case]
        metric_count = len(metric_scored)
        by_metric[metric] = {
            "cases": len(metric_cases),
            "scored_cases": metric_count,
            "budget_infeasible_cases": sum(
                case.get("status") == "budget_infeasible" for case in metric_cases
            ),
            "macro_relevant_f1": round(
                sum(case["relevant_f1"] for case in metric_scored) / metric_count, 3
            )
            if metric_count
            else None,
            "macro_query_agnostic_f1": round(
                sum(case["query_agnostic_f1"] for case in metric_scored) / metric_count, 3
            )
            if metric_count
            else None,
            "macro_query_aware_f1_delta": round(
                sum(case["query_aware_f1_delta"] for case in metric_scored) / metric_count, 3
            )
            if metric_count
            else None,
            "query_aware_case_win_rate": round(
                sum(case["query_aware_f1_delta"] > 0 for case in metric_scored) / metric_count,
                3,
            )
            if metric_count
            else None,
        }
    summary = {
        "cases": len(results),
        "scored_cases": count,
        "budget_infeasible_cases": len(infeasible),
        "invalid_cases": len(invalid),
        "passed_invariants": sum(not case["checks"] for case in scored),
        "macro_relevant_precision": round(sum(c["relevant_precision"] for c in scored) / count, 3)
        if count
        else 0.0,
        "macro_relevant_recall": round(sum(c["relevant_recall"] for c in scored) / count, 3)
        if count
        else 0.0,
        "macro_relevant_f1": round(sum(c["relevant_f1"] for c in scored) / count, 3)
        if count
        else 0.0,
        "macro_query_agnostic_f1": round(sum(c["query_agnostic_f1"] for c in scored) / count, 3)
        if count
        else 0.0,
        "macro_query_aware_f1_delta": round(
            sum(c["query_aware_f1_delta"] for c in scored) / count, 3
        )
        if count
        else 0.0,
        "query_aware_case_win_rate": round(
            sum(c["query_aware_f1_delta"] > 0 for c in scored) / count, 3
        )
        if count
        else 0.0,
        "mean_payload_reduction_pct": round(sum(c["reduction_pct"] for c in scored) / count, 1)
        if count
        else 0.0,
        "mean_query_agnostic_payload_reduction_pct": round(
            sum(c["query_agnostic_reduction_pct"] for c in scored) / count, 1
        )
        if count
        else 0.0,
        "all_invariants_pass": bool(scored)
        and not invalid
        and all(not case["checks"] for case in scored),
        "all_cases_scored": len(scored) == len(results),
    }
    return {"summary": summary, "by_metric": by_metric, "cases": results}


def evaluate_sweep(
    cases: list[dict[str, Any]], store: MarkdownStore, ratios: list[float]
) -> dict[str, Any]:
    """Evaluate one relevance set at several relative context budgets."""
    if not ratios:
        raise ValueError("budget sweep must contain at least one ratio")
    if any(
        isinstance(ratio, bool)
        or not isinstance(ratio, (int, float))
        or not math.isfinite(ratio)
        or not 0 < ratio <= 1
        for ratio in ratios
    ):
        raise ValueError("budget ratios must be finite values greater than 0 and at most 1")
    if len(set(ratios)) != len(ratios):
        raise ValueError("budget ratios must be unique")

    runs = []
    frontier = []
    for ratio in ratios:
        report = evaluate(cases, store, ratio)
        summary = report["summary"]
        runs.append({"budget_ratio": ratio, **report})
        frontier.append(
            {
                "budget_ratio": ratio,
                "scored_cases": summary["scored_cases"],
                "budget_infeasible_cases": summary["budget_infeasible_cases"],
                "macro_relevant_f1": summary["macro_relevant_f1"],
                "macro_query_agnostic_f1": summary["macro_query_agnostic_f1"],
                "macro_query_aware_f1_delta": summary["macro_query_aware_f1_delta"],
                "mean_payload_reduction_pct": summary["mean_payload_reduction_pct"],
                "mean_query_agnostic_payload_reduction_pct": summary[
                    "mean_query_agnostic_payload_reduction_pct"
                ],
                "all_invariants_pass": summary["all_invariants_pass"],
            }
        )

    return {
        "summary": {
            "budget_ratios": ratios,
            "case_count_per_run": len(cases),
            "all_invariants_pass": all(row["all_invariants_pass"] for row in frontier),
        },
        "frontier": frontier,
        "runs": runs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN)
    parser.add_argument("--kg-root", type=Path, default=default_kg_root())
    parser.add_argument("--budget-ratio", type=float, help="single relative budget, from >0 to 1")
    parser.add_argument(
        "--budget-ratios",
        type=float,
        nargs="+",
        help="evaluate several relative budgets in one run",
    )
    args = parser.parse_args(argv)
    if args.budget_ratio is not None and args.budget_ratios is not None:
        parser.error("use only one of --budget-ratio or --budget-ratios")
    ratio = 0.7 if args.budget_ratio is None else args.budget_ratio
    if args.budget_ratios is None and (not math.isfinite(ratio) or not 0 < ratio <= 1):
        parser.error("--budget-ratio must be finite, greater than 0, and at most 1")
    try:
        cases = _load_cases(args.golden)
        store = MarkdownStore(args.kg_root)
        if args.budget_ratios is not None:
            report = evaluate_sweep(cases, store, args.budget_ratios)
            passed = report["summary"]["all_invariants_pass"]
        else:
            report = evaluate(cases, store, ratio)
            passed = report["summary"]["all_invariants_pass"]
    except (OSError, ValueError, json.JSONDecodeError, KeyError) as exc:
        print(f"context budget evaluation failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
