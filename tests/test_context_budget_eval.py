import json
from pathlib import Path

import pytest

from eval.run_context_budget_eval import _load_cases, evaluate
from mcp_server.kgstore import MarkdownStore, default_kg_root

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"


def test_context_budget_eval_reports_retrieval_and_pack_invariants():
    cases = _load_cases(EVAL_DIR / "context_budget_golden.json")
    report = evaluate(cases, MarkdownStore(default_kg_root()), ratio=0.7)

    assert report["summary"]["all_invariants_pass"]
    assert report["summary"]["cases"] == 3
    assert report["summary"]["macro_relevant_recall"] > 0
    assert report["summary"]["mean_payload_reduction_pct"] > 0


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
