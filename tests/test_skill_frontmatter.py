"""Every skill and command has valid frontmatter; PLUGIN-owned skills have the required sections."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SKILLS = sorted((REPO / "skills").glob("*/SKILL.md"))
COMMANDS = sorted((REPO / "commands").glob("*.md"))

PLUGIN_SKILLS = (
    "causal",
    "stats",
    "viz",
    "voc",
    "slack",
    "model-routing",
    "business-review",
    "pr-review",
    "pr-review-invoke",
    "github-crawler",
    "external-kb",
    "agent-hub",
    "account-health",
    "daily-brief",
    "insights",
    "warehouse",
    "analyst-coach",
)
PLUGIN_COMMANDS = (
    "spa",
    "spa-doctor",
    "spa-contribute",
    "spa-external-contribute",
    "spa-pr-review-sweep",
)
_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def frontmatter(path: Path) -> tuple[dict, str]:
    text = path.read_text("utf-8")
    m = _FRONTMATTER.match(text)
    assert m, f"{path} has no frontmatter block"
    meta = yaml.safe_load(m.group(1))
    assert isinstance(meta, dict), f"{path} frontmatter is not a mapping"
    return meta, text[m.end() :]


def _id(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def test_skills_exist():
    assert SKILLS


def test_skill_descriptions_fit_shared_context_budget():
    descriptions = [frontmatter(path)[0]["description"] for path in SKILLS]
    assert sum(map(len, descriptions)) <= 6000


@pytest.mark.parametrize("path", SKILLS, ids=_id)
def test_skill_frontmatter(path):
    meta, body = frontmatter(path)
    assert meta.get("name") == path.parent.name, "name must match the directory"
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", meta["name"])
    desc = meta.get("description")
    assert isinstance(desc, str) and 60 <= len(desc) <= 1024, "description length"
    assert body.strip(), "empty body"


@pytest.mark.parametrize("path", SKILLS, ids=_id)
def test_skill_metadata_has_author_and_search_tags(path):
    metadata = frontmatter(path)[0].get("metadata")
    assert isinstance(metadata, dict)
    assert metadata.get("author") == "Rajkumar-Ravichandran"
    tags = metadata.get("tags")
    assert isinstance(tags, list) and 1 <= len(tags) <= 5
    assert all(
        isinstance(tag, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", tag) for tag in tags
    )
    assert len(tags) == len(set(tags))


@pytest.mark.parametrize("name", PLUGIN_SKILLS)
def test_plugin_skill_present_with_sections(name):
    path = REPO / "skills" / name / "SKILL.md"
    assert path.is_file(), f"skills/{name}/SKILL.md missing"
    meta, body = frontmatter(path)
    headings = {h.strip().lower() for h in re.findall(r"^##\s+(.+)$", body, re.MULTILINE)}
    assert "when to use" in headings
    assert "output" in headings
    assert headings & {"steps", "steps per pr", "routing rules", "rules"}, headings
    if name not in {"model-routing", "viz"}:
        assert "gates" in headings or "people-level gates" in headings, headings
    # Trigger phrases: the description quotes at least two example requests.
    assert meta["description"].count('"') >= 4, "description needs quoted trigger phrases"


@pytest.mark.parametrize("name", ["causal", "stats"])
def test_modeling_skills_require_confirmed_brief(name):
    text = (REPO / "skills" / name / "SKILL.md").read_text("utf-8")
    assert "Modeling Brief" in text
    assert re.search(r"confirm", text, re.IGNORECASE)


@pytest.mark.parametrize("name", ["slack", "business-review", "pr-review", "pr-review-invoke"])
def test_external_write_skills_default_to_dry_run(name):
    text = (REPO / "skills" / name / "SKILL.md").read_text("utf-8").lower()
    assert "dry run" in text
    assert "confirm" in text


def test_external_kb_is_advisory_and_local_wins():
    text = (REPO / "skills" / "external-kb" / "SKILL.md").read_text("utf-8").lower()
    assert "advisory" in text
    assert "local wins" in text or "local kg first" in text


def test_analyst_coach_is_opt_in_and_preserves_analysis_gates():
    text = (REPO / "skills" / "analyst-coach" / "SKILL.md").read_text("utf-8")
    normalized = " ".join(text.split())
    assert "only when the user asks" in text
    assert "Answer a one-off question normally." in text
    assert "one question and wait" in text
    assert "run `kg-resolver` before every metric" in text
    assert "read-only query" in text and "contract" in text
    assert "Modeling Brief" in text
    assert "conceptual hypothetical only" in text
    assert "ground_truth.json" in text
    assert "active conversation only" in text
    assert "do not repeat or save it" in normalized
    assert "conversation-local estimates" in text
    assert "after at least two other" in normalized


def test_analyst_coach_keeps_a_bounded_socratic_learning_loop():
    text = (REPO / "skills" / "analyst-coach" / "SKILL.md").read_text("utf-8")
    normalized = " ".join(text.split())

    required_stages = (
        "Set the learning goal",
        "Check current understanding",
        "Show a tentative skill map",
        "Teach one step at a time",
        "Practice with evidence",
        "Review and assess",
        "End cleanly",
    )
    positions = [text.index(stage) for stage in required_stages]
    assert positions == sorted(positions)

    assert "Split it into 3–6 practical subskills." in text
    assert "Ask up to three diagnostic questions, one per turn." in text
    assert (
        "The user can skip the diagnostic or request a direct explanation at any time."
        in normalized
    )
    assert "After two unsuccessful attempts, explain the point briefly" in normalized
    assert "Raise a level only after two independent checks" in normalized
    assert "Level 5 also requires a new edge case." in normalized
    assert (
        "Do not write learner answers, skill maps, or customer facts to files or the knowledge graph."
        in normalized
    )


@pytest.mark.parametrize(
    "name,domain", [("agent-hub", "agent-hub"), ("account-health", "account-health")]
)
def test_routing_layers_reference_their_domain(name, domain):
    text = (REPO / "skills" / name / "SKILL.md").read_text("utf-8")
    assert f"knowledge_graph/domains/{domain}" in text
    assert "## Routing rules" in text


@pytest.mark.parametrize("name", PLUGIN_COMMANDS)
def test_plugin_commands_present(name):
    path = REPO / "commands" / f"{name}.md"
    assert path.is_file()
    meta, body = frontmatter(path)
    assert isinstance(meta.get("description"), str) and meta["description"].strip()
    assert body.strip()


@pytest.mark.parametrize("path", COMMANDS, ids=_id)
def test_command_frontmatter(path):
    meta, _ = frontmatter(path)
    assert isinstance(meta.get("description"), str) and meta["description"].strip()
