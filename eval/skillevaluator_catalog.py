"""Packaged KGA skills that must pass SkillEvaluator tier-1 before release."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"

# Kept in sync with skills/ (25 folders). CI matrix uses this list.
TIER1_SKILL_IDS: tuple[str, ...] = (
    "account-health",
    "agent-hub",
    "analyst-coach",
    "business-review",
    "causal",
    "contribute",
    "daily-brief",
    "external-kb",
    "github-crawler",
    "insights",
    "judge",
    "kg-resolver",
    "metrics",
    "model-routing",
    "new-domain",
    "orchestration",
    "pr-review",
    "pr-review-invoke",
    "rca",
    "slack",
    "sql",
    "stats",
    "viz",
    "voc",
    "warehouse",
)


def discover_skill_ids(skills_dir: Path | None = None) -> list[str]:
    root = skills_dir or SKILLS_DIR
    found = sorted(
        path.name
        for path in root.iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file()
    )
    return found


def assert_catalog_matches_disk() -> None:
    """Raise when skills/ drifts from TIER1_SKILL_IDS."""
    found = discover_skill_ids()
    expected = list(TIER1_SKILL_IDS)
    if found != expected:
        raise ValueError(
            "TIER1_SKILL_IDS is out of sync with skills/; "
            f"disk={found!r} catalog={expected!r}"
        )