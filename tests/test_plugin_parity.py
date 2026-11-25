"""scripts/check_plugin_parity.py detects bundle drift and broken references."""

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


build_plugin = _load("build_plugin")
parity = _load("check_plugin_parity")


@pytest.fixture
def bundle(tmp_path) -> Path:
    out = tmp_path / "plugin"
    build_plugin.assemble(out)
    return out


# --- drift -----------------------------------------------------------------------------


def test_fresh_bundle_has_no_drift(bundle):
    assert parity.check_drift(REPO, bundle) == []
    assert parity.check_manifest(bundle) == []


def test_hand_edit_is_detected(bundle):
    skill = next(iter(sorted((bundle / "skills").glob("*/SKILL.md"))))
    skill.write_text(skill.read_text("utf-8") + "\nhand edit\n", encoding="utf-8")
    problems = parity.check_drift(REPO, bundle)
    rel = skill.relative_to(bundle).as_posix()
    assert any(rel in p and "differs" in p for p in problems)
    assert any(rel in p for p in parity.check_manifest(bundle))


def test_extra_file_is_detected(bundle):
    (bundle / "skills" / "rogue.md").write_text("not from source")
    problems = parity.check_drift(REPO, bundle)
    assert any("skills/rogue.md" in p and "not produced" in p for p in problems)
    assert any("skills/rogue.md" in p for p in parity.check_manifest(bundle))


def test_missing_file_is_detected(bundle):
    (bundle / "scripts" / "spa-python").unlink()
    problems = parity.check_drift(REPO, bundle)
    assert any("scripts/spa-python" in p and "missing" in p for p in problems)


def test_missing_bundle_is_reported(tmp_path):
    problems = parity.check_drift(REPO, tmp_path / "nope")
    assert problems and "does not exist" in problems[0]


def test_compare_trees():
    assert parity.compare_trees({"a": "1"}, {"a": "1"}) == []
    out = parity.compare_trees({"a": "1", "b": "2"}, {"a": "9", "c": "3"})
    assert len(out) == 3


# --- reference extraction --------------------------------------------------------------


def test_code_spans_cover_fences_and_inline():
    text = "Use `spa sql` here.\n\n```bash\nspa kg validate\n```\nprose spa metric\n"
    spans = parity.code_spans(text)
    assert "spa sql" in spans
    assert any("spa kg validate" in s for s in spans)
    assert not any("prose" in s for s in spans)


def test_extract_paths_handles_placeholders():
    assert parity.extract_paths("see knowledge_graph/core/metrics/fcr_rate.md.") == [
        "knowledge_graph/core/metrics/fcr_rate.md"
    ]
    assert parity.extract_paths("knowledge_graph/_templates/<type>.md") == [
        "knowledge_graph/_templates/"
    ]
    assert parity.extract_paths("$SPA_HOME/output/x.md") == []
    assert parity.extract_paths("${CLAUDE_PLUGIN_ROOT}/scripts/spa-python") == []


def test_extract_cli_and_slash_commands():
    calls = parity.extract_cli('spa kg review list\nx | spa sql "SELECT 1"\nspa-python')
    assert ("kg", "review") in calls
    assert any(c[0] == "sql" for c in calls)
    assert not any(c[0] == "python" for c in calls)
    assert parity.extract_slash_commands("run /spa-doctor or `/spa` now; path a/spa-x") == [
        "spa-doctor",
        "spa",
    ]


def test_extract_modules():
    assert parity.extract_modules("from spa.analytics.stats import x") == ["spa.analytics.stats"]
    assert parity.extract_modules("python -m spa.cli kg") == ["spa.cli"]
    assert parity.extract_modules("spa.sql.executor") == ["spa.sql.executor"]


# --- reference checking in a synthetic repo --------------------------------------------


def _fake_repo(tmp_path: Path, skill_body: str, parity_text: str = "") -> Path:
    repo = tmp_path / "repo"
    (repo / "skills" / "demo").mkdir(parents=True)
    (repo / "commands").mkdir()
    (repo / "commands" / "spa-doctor.md").write_text("---\ndescription: x\n---\n")
    (repo / "scripts").mkdir()
    (repo / "scripts" / "real.py").write_text("")
    (repo / "src" / "spa").mkdir(parents=True)
    (repo / "src" / "spa" / "__init__.py").write_text("")
    (repo / "src" / "spa" / "tools.py").write_text("def helper():\n    pass\n")
    scope = repo / "docs"
    scope.mkdir()
    (scope / "MAINTAINER_SCOPE.md").write_text(parity_text)
    (repo / "skills" / "demo" / "SKILL.md").write_text(skill_body)
    return repo


def test_existing_references_pass(tmp_path):
    body = "`scripts/real.py`, `/spa-doctor`, `spa.tools.helper`\n```python\nfrom spa.tools import helper\n```\n"
    repo = _fake_repo(tmp_path, body)
    errors, pending, _ = parity.check_references(repo)
    assert errors == []
    # No src/spa/cli.py in the fake repo, so nothing CLI-related is pending either.
    assert pending == []


def test_missing_path_module_and_command_fail(tmp_path):
    body = "`scripts/ghost.py` then `/spa-ghost` and `from spa.ghost import x`\n"
    repo = _fake_repo(tmp_path, body)
    errors, _, _ = parity.check_references(repo)
    joined = "\n".join(errors)
    assert "scripts/ghost.py" in joined
    assert "/spa-ghost" in joined
    assert "spa.ghost" in joined


def test_planned_reference_is_pending_not_failure(tmp_path):
    body = "`scripts/slack_bridge.py`\n"
    repo = _fake_repo(tmp_path, body, parity_text="| slack | scripts/slack_bridge.py | TOOLS |")
    errors, pending, _ = parity.check_references(repo)
    assert errors == []
    assert any("slack_bridge.py" in p for p in pending)


def test_cli_unavailable_is_pending(tmp_path):
    repo = _fake_repo(tmp_path, '```bash\nspa sql "SELECT 1"\n```\n')
    errors, pending, _ = parity.check_references(repo)
    assert errors == []
    assert any("spa sql" in p for p in pending)


def test_unknown_cli_subcommand_fails(tmp_path):
    repo = _fake_repo(tmp_path, "```bash\nspa frobnicate\nspa kg explode\n```\n")
    (repo / "src" / "spa" / "cli.py").write_text(
        "import argparse\n\n"
        "def build_parser():\n"
        "    p = argparse.ArgumentParser(prog='spa')\n"
        "    sub = p.add_subparsers()\n"
        "    k = sub.add_parser('kg')\n"
        "    k.add_subparsers().add_parser('validate')\n"
        "    sub.add_parser('sql')\n"
        "    return p\n"
    )
    errors, _, _ = parity.check_references(repo)
    joined = "\n".join(errors)
    assert "spa frobnicate" in joined
    assert "spa kg explode" in joined


def test_strict_mode_fails_pending(tmp_path, monkeypatch):
    repo = _fake_repo(tmp_path, "`scripts/slack_bridge.py`\n", "scripts/slack_bridge.py")
    monkeypatch.setattr(parity, "check_drift", lambda *a: [])
    assert parity.run(repo, strict=False).ok
    assert not parity.run(repo, strict=True).ok


def test_routing_core_staleness(tmp_path):
    repo = tmp_path / "r"
    (repo / "hooks").mkdir(parents=True)
    (repo / "AGENTS.md").write_text("# Core\nrule\n")
    errors, notes = parity.check_routing_core(repo)
    assert errors == [] and notes
    (repo / "hooks" / "routing-core.md").write_text("old")
    errors, _ = parity.check_routing_core(repo)
    assert errors
