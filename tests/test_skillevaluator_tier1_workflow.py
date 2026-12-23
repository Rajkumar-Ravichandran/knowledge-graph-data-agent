"""SkillEvaluator tier-1 workflow stays catalog-driven (no hardcoded matrix list)."""

from __future__ import annotations

from pathlib import Path

WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "workflows"
    / "skillevaluator-tier1.yml"
)


def test_tier1_matrix_uses_catalog_json_output() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "outputs:" in text
    assert "skills_json: ${{ steps.skills.outputs.json }}" in text
    assert "fromJSON(needs.catalog.outputs.skills_json)" in text
    assert "TIER1_SKILL_IDS" in text
    # Legacy manual matrix lists should not reappear.
    assert "matrix:\n        skill:\n          - sql" not in text