import json
from pathlib import Path

import pytest

from eval.run_context_budget_eval import _load_cases, evaluate, evaluate_sweep
from mcp_server.kgstore import MarkdownStore, default_kg_root

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"


def test_context_budget_eval_reports_retrieval_and_pack_invariants():
    cases = _load_cases(EVAL_DIR / "context_budget_golden.json")
    report = evaluate(cases, MarkdownStore(default_kg_root()), ratio=0.7)

    assert report["summary"]["all_invariants_pass"]
    assert report["summary"]["cases"] == 36
    assert report["summary"]["scored_cases"] == 28
    assert report["summary"]["budget_infeasible_cases"] == 8
    assert report["summary"]["invalid_cases"] == 0
    assert not report["summary"]["all_cases_scored"]
    assert report["summary"]["macro_relevant_recall"] > 0
    assert report["summary"]["macro_query_aware_f1_delta"] > 0
    assert report["summary"]["query_aware_case_win_rate"] > 0.8
    assert report["summary"]["mean_payload_reduction_pct"] > 0
    assert report["by_metric"]["csat_rate"]["budget_infeasible_cases"] == 5
    assert report["by_metric"]["nps"]["budget_infeasible_cases"] == 3
    assert all(
        case.get("status") == "budget_infeasible"
        for case in report["cases"]
        if "relevant_f1" not in case
    )


def test_context_budget_eval_reports_safe_refusal_when_core_cannot_fit():
    cases = _load_cases(EVAL_DIR / "context_budget_golden.json")
    report = evaluate(cases, MarkdownStore(default_kg_root()), ratio=0.7)

    refused = {
        case["id"]: case for case in report["cases"] if case.get("status") == "budget_infeasible"
    }
    assert refused
    assert all(case["minimum_chars"] > case["budget_chars"] for case in refused.values())


def test_context_budget_eval_covers_all_metrics_when_full_context_budget_is_allowed():
    cases = _load_cases(EVAL_DIR / "context_budget_golden.json")
    report = evaluate(cases, MarkdownStore(default_kg_root()), ratio=1.0)

    assert report["summary"]["all_invariants_pass"]
    assert report["summary"]["all_cases_scored"]
    assert report["summary"]["scored_cases"] == 36
    assert report["summary"]["budget_infeasible_cases"] == 0
    assert report["summary"]["macro_query_aware_f1_delta"] > 0
    assert len(report["by_metric"]) == 7
    assert all(metric["scored_cases"] > 0 for metric in report["by_metric"].values())


def test_context_budget_sweep_matches_individual_runs_and_reports_tradeoffs():
    cases = _load_cases(EVAL_DIR / "context_budget_golden.json")
    store = MarkdownStore(default_kg_root())
    ratios = [0.7, 0.9]
    sweep = evaluate_sweep(cases, store, ratios)

    assert sweep["summary"]["budget_ratios"] == ratios
    assert sweep["summary"]["all_invariants_pass"]
    assert [row["scored_cases"] for row in sweep["frontier"]] == [28, 33]
    for ratio, run in zip(ratios, sweep["runs"], strict=True):
        assert run["budget_ratio"] == ratio
        assert run["summary"] == evaluate(cases, store, ratio)["summary"]


def test_context_budget_sweep_rejects_invalid_or_duplicate_ratios():
    cases = _load_cases(EVAL_DIR / "context_budget_golden.json")
    store = MarkdownStore(default_kg_root())

    with pytest.raises(ValueError, match="finite values"):
        evaluate_sweep(cases, store, [0.7, float("nan")])
    with pytest.raises(ValueError, match="unique"):
        evaluate_sweep(cases, store, [0.7, 0.7])
    with pytest.raises(ValueError, match="finite values"):
        evaluate_sweep(cases, store, [True])


def test_context_budget_eval_rejects_invalid_schema(tmp_path):
    path = tmp_path / "golden.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "description": "Invalid section test.",
                "labeling_rule": "Directly relevant labels only.",
                "cases": [
                    {
                        "id": "bad",
                        "metric": "fcr_rate",
                        "query": "vendor channel",
                        "labeling_note": "This invalid case tests section validation.",
                        "relevant": {"unknown_section": ["vendor"]},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="relevant must map"):
        _load_cases(path)
