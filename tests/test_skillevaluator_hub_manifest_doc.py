"""SkillEvaluator CI doc lists hub manifest cases for tier-1 compose stack."""

from __future__ import annotations

from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "docs" / "integrations" / "SKILL_EVALUATOR_CI.md"


def test_skillevaluator_ci_doc_hub_manifest_cases() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert "skillevaluator-tier1-fail" in text
    assert "autofa-kga-tier1-sketch" in text
    assert "portfolio_goal_verify.sh" in text
    assert "compose_skillevaluator_discover.py" in text
    assert "compose_tier1_discover_stack.py" in text
