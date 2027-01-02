"""The Codex skill bundle is generated from skills/ without overwriting user-owned skills."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


builder = _load("build_codex_skills")


def test_checked_in_codex_bundle_matches_all_source_skills():
    builder.check(REPO / "skills", REPO / ".agents" / "skills")


def test_resolver_description_shows_its_trigger_before_menu_truncation():
    skill = (REPO / "skills" / "kg-resolver" / "SKILL.md").read_text(encoding="utf-8")
    description = next(
        line.removeprefix("description:").strip()
        for line in skill.splitlines()
        if line.startswith("description:")
    )
    assert "Use before every warehouse data question" in description[:57]
    assert "Do not use for non-warehouse tasks" in description


def test_build_is_repeatable_and_preserves_unmanaged_skills(tmp_path):
    out = tmp_path / "skills"
    custom = out / "personal-helper"
    custom.mkdir(parents=True)
    (custom / "SKILL.md").write_text("user-owned skill\n", encoding="utf-8")

    builder.build(REPO / "skills", out)
    builder.check(REPO / "skills", out)
    builder.build(REPO / "skills", out)
    builder.check(REPO / "skills", out)

    assert (custom / "SKILL.md").read_text(encoding="utf-8") == "user-owned skill\n"
    source_count = len(list((REPO / "skills").glob("*/SKILL.md")))
    assert len(list(out.glob("*/SKILL.md"))) == source_count + 1


def test_build_refuses_to_replace_unmanaged_skill_with_same_name(tmp_path):
    out = tmp_path / "skills"
    collision = out / "sql"
    collision.mkdir(parents=True)
    marker = collision / "SKILL.md"
    marker.write_text("unmanaged content\n", encoding="utf-8")

    with pytest.raises(ValueError, match="refusing to overwrite unmanaged Codex skill"):
        builder.build(REPO / "skills", out)

    assert marker.read_text(encoding="utf-8") == "unmanaged content\n"


def test_check_detects_a_modified_generated_skill(tmp_path):
    out = tmp_path / "skills"
    builder.build(REPO / "skills", out)
    target = out / "kg-resolver" / "SKILL.md"
    target.write_text(target.read_text(encoding="utf-8") + "\nlocal edit\n", encoding="utf-8")

    with pytest.raises(ValueError, match="generated Codex skill file differs"):
        builder.check(REPO / "skills", out)


def test_build_rejects_path_traversal_in_previous_manifest(tmp_path):
    out = tmp_path / "skills"
    out.mkdir()
    outside = tmp_path / "outside-marker"
    outside.write_text("preserve me\n", encoding="utf-8")
    (out / builder.MANIFEST).write_text(
        '{"schema_version":1,"generator":"scripts/build_codex_skills.py",'
        '"skills":["../outside-marker"],"files":{}}\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="invalid skill list"):
        builder.build(REPO / "skills", out)

    assert outside.read_text(encoding="utf-8") == "preserve me\n"


def test_build_rejects_symlinked_skill_directory(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    external = tmp_path / "external-skill"
    external.mkdir()
    (external / "SKILL.md").write_text(
        "---\nname: external-skill\ndescription: external\n---\n", encoding="utf-8"
    )
    (source / "external-skill").symlink_to(external, target_is_directory=True)

    with pytest.raises(ValueError, match="skill directory cannot be a symlink"):
        builder.build(source, tmp_path / "out")


def test_build_rejects_symlinked_source_directory(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    linked_source = tmp_path / "linked-source"
    linked_source.symlink_to(source, target_is_directory=True)

    with pytest.raises(ValueError, match="skills source directory cannot be a symlink"):
        builder.build(linked_source, tmp_path / "out")


@pytest.mark.parametrize(
    "metadata, message",
    [
        ("", "metadata must be a YAML object"),
        ("metadata: []", "metadata must be a YAML object"),
        (
            "metadata:\n  author: someone-else\n  tags: [analytics]",
            "metadata.author must identify the skill author",
        ),
        (
            "metadata:\n  author: Rajkumar-Ravichandran\n  tags: []",
            "metadata.tags must contain 1–5 unique slug values",
        ),
        (
            "metadata:\n  author: Rajkumar-Ravichandran\n  tags: [analytics, analytics]",
            "metadata.tags must contain 1–5 unique slug values",
        ),
        (
            "metadata:\n  author: Rajkumar-Ravichandran\n  tags: [bad tag]",
            "metadata.tags must contain 1–5 unique slug values",
        ),
    ],
)
def test_build_rejects_invalid_skill_discovery_metadata(tmp_path, metadata, message):
    source = tmp_path / "source"
    skill = source / "sample-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: sample-skill\ndescription: A sample skill for metadata validation.\n"
        f"{metadata}\n---\n# Sample\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=message):
        builder.build(source, tmp_path / "out")
