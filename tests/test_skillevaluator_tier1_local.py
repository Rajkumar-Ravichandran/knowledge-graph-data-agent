from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_tier1_runner_uses_the_local_skill_catalog() -> None:
    runner = (ROOT / "eval" / "run_skillevaluator_tier1_matrix.py").read_text(encoding="utf-8")
    catalog = (ROOT / "eval" / "skillevaluator_catalog.py").read_text(encoding="utf-8")
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "TIER1_SKILL_IDS" in runner
    assert "assert_catalog_matches_disk" in runner
    assert "skillevaluator-compose" in makefile
    assert "TIER1_SKILL_IDS" in catalog


def test_repository_has_no_github_actions_workflows() -> None:
    workflow_dir = ROOT / ".github" / "workflows"
    workflows = [*workflow_dir.glob("*.yml"), *workflow_dir.glob("*.yaml")]
    assert workflows == []
