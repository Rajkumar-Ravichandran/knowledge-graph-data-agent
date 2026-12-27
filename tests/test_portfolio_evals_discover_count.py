"""PORTFOLIO_EVALS stays aligned with TraceBench portable-discover smoke count."""

from __future__ import annotations

from pathlib import Path

# TraceBench: tests/test_portfolio_discover_smoke.EXPECTED_DISCOVER_IMPORTERS
EXPECTED_PORTABLE_DISCOVER_IMPORTERS = 173

ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_EVALS = ROOT / "docs" / "PORTFOLIO_EVALS.md"


def test_portfolio_evals_portable_importer_count() -> None:
    text = PORTFOLIO_EVALS.read_text(encoding="utf-8")
    assert f"**{EXPECTED_PORTABLE_DISCOVER_IMPORTERS}**" in text
    assert "**20**" not in text
    assert "19 importers" not in text


def test_portfolio_evals_hub_compose_catalog() -> None:
    text = PORTFOLIO_EVALS.read_text(encoding="utf-8")
    assert "DISCOVER_COMPOSE_CATALOG" in text
    assert "**4** portfolio" in text
    assert "DISCOVER_SHIP_MANIFEST_INDEX" in text
    assert "skillevaluator-tier1-fail" in text
    assert "autofa-kga-tier1-sketch" in text
    assert "portfolio_goal_verify.sh" in text
    assert "AEC_DISCOVER" in text
    assert "AEC_DISCOVER_COMPOSE" in text
    assert "TEB_DISCOVER" in text
    assert "TEB_DISCOVER_COMPOSE" in text
    assert "**165** trend + **4** portfolio" in text
    assert "SKILLSBENCH_DISCOVER" in text
    assert "NEMOGYM_DISCOVER" in text
    assert "ASSERT_EVAL_DISCOVER" in text
    assert "WAKU_GATE_DISCOVER" in text
    assert "HINDSIGHT_SESSION_DISCOVER" in text
    assert "SAFELABS_EVAL_DISCOVER" in text
    assert "CLAWPROBENCH_DISCOVER" in text
    assert "AGENTDOJO_DISCOVER" in text
    assert "PINCHBENCH_DISCOVER" in text
    assert "SECLAW_DISCOVER" in text
    assert "WAZA_DISCOVER" in text
    assert "WAZA_DISCOVER_COMPOSE" in text


def test_portfolio_evals_tier1_skill_count() -> None:
    from eval.skillevaluator_catalog import TIER1_SKILL_IDS

    text = PORTFOLIO_EVALS.read_text(encoding="utf-8")
    assert "TIER1_SKILL_IDS" in text
    assert (
        f"**{len(TIER1_SKILL_IDS)}**" in text or f"({len(TIER1_SKILL_IDS)} packaged skills)" in text
    )
