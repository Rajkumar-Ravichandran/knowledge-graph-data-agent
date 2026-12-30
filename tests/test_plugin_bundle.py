"""The plugin bundle built by scripts/build_plugin.py is complete, deterministic and runnable."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tomllib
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


def _tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture(scope="module")
def bundle(tmp_path_factory) -> tuple[Path, dict]:
    out = tmp_path_factory.mktemp("plugin") / "bundle"
    manifest = build_plugin.assemble(out)
    return out, manifest


def test_core_files_present(bundle):
    out, _ = bundle
    for rel in (
        ".claude-plugin/plugin.json",
        "MANIFEST.json",
        "README.md",
        "plugin-extended-metadata.json",
        "scripts/spa-python",
        "scripts/spa",
        "scripts/pyproject.toml",
        "lib/spa/__init__.py",
        "lib/spa/paths.py",
        "knowledge_graph/SCHEMA.md",
    ):
        assert (out / rel).is_file(), rel


def test_every_skill_and_command_is_bundled_unchanged(bundle):
    out, _ = bundle
    for skill in sorted((REPO / "skills").glob("*/SKILL.md")):
        rel = skill.relative_to(REPO)
        assert (out / rel).read_bytes() == skill.read_bytes(), rel
    commands = sorted((REPO / "commands").glob("*.md"))
    assert commands, "commands/ is empty"
    for command in commands:
        rel = command.relative_to(REPO)
        assert (out / rel).read_bytes() == command.read_bytes(), rel


@pytest.mark.parametrize("sub", ["agents", "hooks"])
def test_agent_layer_dirs_bundled_when_present(bundle, sub):
    out, _ = bundle
    src = REPO / sub
    if not src.is_dir():
        pytest.skip(f"{sub}/ not written yet")
    for path in sorted(src.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            rel = path.relative_to(REPO).as_posix()
            if rel == "hooks/routing-core.md":
                continue
            assert (out / rel).is_file(), rel


def test_library_is_bundled_as_lib(bundle):
    out, _ = bundle
    for path in sorted((REPO / "src" / "spa").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(REPO / "src").as_posix()
        assert (out / "lib" / rel).read_bytes() == path.read_bytes(), rel


def test_knowledge_graph_bundled_in_full(bundle):
    out, _ = bundle
    for path in sorted((REPO / "knowledge_graph").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            rel = path.relative_to(REPO)
            assert (out / rel).read_bytes() == path.read_bytes(), rel
    if (REPO / "knowledge_graph" / "log").is_dir():
        assert (out / "knowledge_graph" / "log").is_dir()


def test_bundled_knowledge_graph_validates_like_source(bundle, tmp_path):
    """The bundled KG gives the same verdict as the source KG: no issue comes from bundling."""
    out, _ = bundle
    if not (out / "lib" / "spa" / "cli.py").is_file():
        pytest.skip("spa CLI not written yet")
    base = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "SPA_HOME": str(tmp_path)}
    source = subprocess.run(
        [sys.executable, "-m", "spa.cli", "kg", "validate"],
        capture_output=True,
        text=True,
        cwd=REPO,
        env={**base, "PYTHONPATH": str(REPO / "src")},
    )
    bundled = subprocess.run(
        [str(out / "scripts" / "spa"), "kg", "validate"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**base, "SPA_PYTHON": sys.executable},
    )
    assert bundled.returncode == source.returncode, bundled.stdout + bundled.stderr
    normalise = lambda text, root: text.replace(str(root.resolve()) + "/", "")  # noqa: E731
    assert normalise(bundled.stdout, out) == normalise(source.stdout, REPO)


def test_eval_golden_set_bundled(bundle):
    out, _ = bundle
    if not (REPO / "eval" / "golden.yaml").is_file():
        pytest.skip("eval/golden.yaml not written yet")
    assert (out / "eval" / "golden.yaml").read_bytes() == (
        REPO / "eval" / "golden.yaml"
    ).read_bytes()


def test_routing_core_rendered_from_agents_md(bundle):
    out, _ = bundle
    if not (REPO / "AGENTS.md").is_file():
        pytest.skip("AGENTS.md not written yet")
    core = (out / "hooks" / "routing-core.md").read_text("utf-8")
    assert core.startswith("<!-- Generated from AGENTS.md")


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not available")
def test_bundled_session_start_injects_routing_core(bundle, tmp_path):
    out, _ = bundle
    if not (out / "hooks" / "session_start.sh").is_file():
        pytest.skip("session_start.sh not written yet")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "SPA_HOME": str(tmp_path / "spa"),
        "CLAUDE_PLUGIN_ROOT": str(out),
    }
    proc = subprocess.run(
        ["bash", str(out / "hooks" / "session_start.sh")],
        input="",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    context = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
    core = (out / "hooks" / "routing-core.md").read_text("utf-8").strip()
    assert "Session scratch directory" in context
    assert core in context


def test_no_junk_or_private_artifacts(bundle):
    out, _ = bundle
    for path in out.rglob("*"):
        assert "__pycache__" not in path.parts, path
        assert path.suffix not in {".pyc", ".duckdb"}, path
        assert path.name not in {"ground_truth.json", ".DS_Store"}, path


def test_manifest_hashes_match_files(bundle):
    out, manifest = bundle
    on_disk = _tree(out)
    on_disk.pop("MANIFEST.json")
    assert {rel: e["sha256"] for rel, e in manifest["files"].items()} == on_disk
    assert json.loads((out / "MANIFEST.json").read_text("utf-8")) == manifest
    for rel, entry in manifest["files"].items():
        assert entry["source"] == "generated" or (REPO / entry["source"]).exists(), rel


def test_build_is_deterministic(bundle, tmp_path):
    out, _ = bundle
    again = tmp_path / "again"
    build_plugin.assemble(again)
    assert _tree(again) == _tree(out)


def test_build_swaps_output_directory(tmp_path):
    out = tmp_path / "plugin"
    out.mkdir()
    (out / "stale.txt").write_text("hand-added")
    build_plugin.build(out)
    assert not (out / "stale.txt").exists()
    assert (out / "MANIFEST.json").is_file()
    assert not list(tmp_path.glob(".plugin-build-*"))


def test_assemble_rejects_symlinked_tree_source(tmp_path, monkeypatch):
    private_file = tmp_path / "private.txt"
    private_file.write_text("PRIVATE_SENTINEL", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "skills-link").symlink_to(private_file)
    monkeypatch.setattr(build_plugin, "TREES", (("skills-link", "skills", True),))
    monkeypatch.setattr(build_plugin, "RUNTIME_SCRIPTS", ())

    with pytest.raises(ValueError, match="source cannot contain symlinks"):
        build_plugin.assemble(tmp_path / "bundle", repo)


def test_assemble_rejects_symlink_inside_source_tree(tmp_path, monkeypatch):
    private_file = tmp_path / "private.txt"
    private_file.write_text("PRIVATE_SENTINEL", encoding="utf-8")
    repo = tmp_path / "repo"
    skills = repo / "skills"
    skills.mkdir(parents=True)
    (skills / "leak.md").symlink_to(private_file)
    monkeypatch.setattr(build_plugin, "TREES", (("skills", "skills", True),))
    monkeypatch.setattr(build_plugin, "RUNTIME_SCRIPTS", ())

    with pytest.raises(ValueError, match="source cannot contain symlinks"):
        build_plugin.assemble(tmp_path / "bundle", repo)


def test_runtime_pyproject_mirrors_root_dependencies(bundle):
    out, _ = bundle
    with (REPO / "pyproject.toml").open("rb") as fh:
        root = tomllib.load(fh)["project"]
    with (out / "scripts" / "pyproject.toml").open("rb") as fh:
        runtime = tomllib.load(fh)["project"]
    assert runtime["dependencies"] == root["dependencies"]
    assert "dev" not in runtime.get("optional-dependencies", {})
    for name, deps in root.get("optional-dependencies", {}).items():
        if name != "dev":
            assert runtime["optional-dependencies"][name] == deps


def test_extended_metadata_lists_entry_points(bundle):
    out, _ = bundle
    meta = json.loads((out / "plugin-extended-metadata.json").read_text("utf-8"))
    plugin = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text("utf-8"))
    assert meta["name"] == plugin["name"]
    assert meta["version"] == plugin["version"]
    skills = sorted(p.parent.name for p in (REPO / "skills").glob("*/SKILL.md"))
    assert meta["entry_points"]["skills"] == skills
    commands = sorted(p.stem for p in (REPO / "commands").glob("*.md"))
    assert meta["entry_points"]["commands"] == commands
    assert meta["runtime"]["launcher"] == "scripts/spa-python"


def test_launchers_are_executable_and_valid_bash(bundle):
    out, _ = bundle
    for rel in ("scripts/spa-python", "scripts/spa"):
        path = out / rel
        assert os.access(path, os.X_OK), rel
        if shutil.which("bash"):
            subprocess.run(["bash", "-n", str(path)], check=True)


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not available")
def test_python_launcher_rejects_unsupported_explicit_interpreter(bundle, tmp_path):
    out, _ = bundle
    unsupported = tmp_path / "python3.12"
    unsupported.write_text(
        '#!/bin/sh\nif [ "$1" = "-c" ]; then exit 1; fi\nexit 0\n',
        encoding="utf-8",
    )
    unsupported.chmod(0o755)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "SPA_HOME": str(tmp_path / "spa"),
        "SPA_PYTHON": str(unsupported),
    }

    proc = subprocess.run(
        [str(out / "scripts" / "spa-python"), "--version"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )

    assert proc.returncode == 127
    assert "Python 3.13–3.15 is required" in proc.stderr


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not available")
def test_launcher_runs_bundled_library(bundle, tmp_path):
    out, _ = bundle
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "SPA_HOME": str(tmp_path / "spa"),
        "SPA_PYTHON": sys.executable,
    }
    code = "import spa.paths as p; print(p.REPO_ROOT); print(p.KG_ROOT)"
    proc = subprocess.run(
        [str(out / "scripts" / "spa-python"), "-c", code],
        capture_output=True,
        text=True,
        env=env,
        check=True,
        cwd=tmp_path,
    )
    repo_root, kg_root = proc.stdout.split()
    assert Path(repo_root).resolve() == out.resolve()
    assert Path(kg_root).resolve() == (out / "knowledge_graph").resolve()


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not available")
def test_cli_wrapper_reaches_spa_cli(bundle, tmp_path):
    out, _ = bundle
    if not (out / "lib" / "spa" / "cli.py").is_file():
        pytest.skip("spa CLI not written yet")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "SPA_HOME": str(tmp_path / "spa"),
        "SPA_PYTHON": sys.executable,
    }
    proc = subprocess.run(
        [str(out / "scripts" / "spa"), "--help"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr
    assert "usage: spa" in proc.stdout


def test_marketplace_points_at_bundle():
    data = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text("utf-8"))
    plugin = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text("utf-8"))
    entries = {p["name"]: p for p in data["plugins"]}
    assert plugin["name"] in entries
    entry = entries[plugin["name"]]
    assert entry["source"] == "./plugin"
    assert entry["version"] == plugin["version"]


def test_palette_is_well_formed():
    import yaml

    palette = yaml.safe_load((REPO / "config" / "palette.yaml").read_text("utf-8"))
    assert len(palette["categorical"]) >= 6
    for key in ("good", "bad", "neutral"):
        assert palette["semantic"][key].startswith("#")
    colours = palette["categorical"] + list(palette["semantic"].values())
    assert all(len(c) == 7 and c.startswith("#") for c in colours)
    assert len(set(palette["categorical"])) == len(palette["categorical"])
