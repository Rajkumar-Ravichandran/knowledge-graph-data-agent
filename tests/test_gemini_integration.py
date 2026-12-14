from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_gemini_context_imports_the_shared_agent_policy() -> None:
    context = (ROOT / "GEMINI.md").read_text(encoding="utf-8")

    assert "@./AGENTS.md" in context


def test_gemini_project_skills_have_discoverable_metadata() -> None:
    skills = sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md"))

    assert skills
    for path in skills:
        content = path.read_text(encoding="utf-8")
        assert content.startswith("---\n"), path
        end = content.find("\n---\n", 4)
        assert end >= 0, path
        metadata = yaml.safe_load(content[4:end])

        assert isinstance(metadata, dict), path
        assert metadata.get("name") == path.parent.name, path
        assert isinstance(metadata.get("description"), str) and metadata["description"].strip(), (
            path
        )


def test_public_setup_documents_gemini_skill_discovery() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    docs_home = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")

    assert "Gemini CLI" in readme
    assert "`.agents/skills/`" in readme
    assert "`/skills list`" in readme
    assert "Gemini CLI" in docs_home
    assert "<code>.agents/skills/</code>" in docs_home
    assert "<code>/skills list</code>" in docs_home
