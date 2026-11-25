"""Shell scripts, git hooks and repo config files owned by the tools layer."""

from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest
import yaml
from test_tools_kgfixture import REPO_ROOT

SHELL_SCRIPTS = [
    "scripts/setup.sh",
    "scripts/sync_kg.sh",
    "scripts/git_hooks/install.sh",
    "scripts/git_hooks/pre-commit",
    "mcp_server/doctor.sh",
]
BASH = shutil.which("bash")


@pytest.mark.skipif(BASH is None, reason="bash not available")
@pytest.mark.parametrize("script", SHELL_SCRIPTS)
def test_shell_scripts_parse_and_are_executable(script):
    path = REPO_ROOT / script
    assert subprocess.run([BASH, "-n", str(path)], capture_output=True).returncode == 0
    assert os.access(path, os.X_OK), f"{script} is not executable"


@pytest.mark.skipif(BASH is None, reason="bash not available")
def test_sync_kg_fails_open_without_neo4j(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NEO4J_")}
    env["HOME"] = str(tmp_path)
    res = subprocess.run(
        [BASH, str(REPO_ROOT / "scripts/sync_kg.sh")],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    assert res.returncode == 0
    assert "nothing to sync" in res.stderr or "skipping" in res.stderr


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    )


@pytest.mark.skipif(BASH is None or shutil.which("git") is None, reason="needs bash and git")
def test_pre_commit_hook_blocks_output_and_installs(tmp_path):
    repo = tmp_path / "r"
    (repo / "scripts" / "git_hooks").mkdir(parents=True)
    for name in ("pre-commit", "install.sh"):
        shutil.copy2(
            REPO_ROOT / "scripts" / "git_hooks" / name, repo / "scripts" / "git_hooks" / name
        )
    _git(repo, "init", "-q")
    res = subprocess.run(
        [BASH, "scripts/git_hooks/install.sh"], cwd=repo, capture_output=True, text=True
    )
    assert res.returncode == 0, res.stderr
    assert (repo / ".git" / "hooks" / "pre-commit").is_symlink()
    (repo / "output").mkdir()
    (repo / "output" / "report.md").write_text("x")
    _git(repo, "add", "-f", "output/report.md")
    blocked = _git(repo, "commit", "-qm", "add output")
    assert blocked.returncode != 0 and "output/" in blocked.stdout + blocked.stderr
    allowed = subprocess.run(
        ["git", "commit", "-qm", "ok"],
        cwd=repo,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "SPA_ALLOW_OUTPUT_COMMIT": "1",
            "SPA_SKIP_HOOKS": "scan",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    )
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr


def test_yaml_configs_parse():
    for rel in (
        ".pre-commit-config.yaml",
        ".github/workflows/migrate-kg.yml",
        ".github/dependabot.yml",
    ):
        assert isinstance(yaml.safe_load((REPO_ROOT / rel).read_text()), dict), rel


def test_migrate_workflow_is_manual_and_secret_gated():
    wf = yaml.safe_load((REPO_ROOT / ".github/workflows/migrate-kg.yml").read_text())
    triggers = wf.get("on") or wf.get(True)  # YAML 1.1 reads a bare `on` key as True
    assert set(triggers) == {"workflow_dispatch"}
    env = wf["jobs"]["migrate"]["env"]
    assert all("secrets." in env[k] for k in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD"))
    assert wf["permissions"] == {"contents": "read"}


def test_json_configs_parse_and_hold_placeholders_only():
    baseline = json.loads((REPO_ROOT / ".secrets.baseline").read_text())
    assert baseline["results"] == {} and baseline["version"]
    mcp = json.loads((REPO_ROOT / ".mcp.json.example").read_text())
    assert mcp["mcpServers"]["spa-kg"]["args"] == ["-m", "mcp_server"]
    assert "<choose-a-password>" in json.dumps(mcp)


def test_env_example_has_no_values_for_secrets():
    for line in (REPO_ROOT / ".env.example").read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        key, _, value = line.partition("=")
        assert not any(s in key for s in ("TOKEN", "PASSWORD", "SECRET")), line
        assert value and "<" not in value  # only harmless defaults are uncommented


def test_codeowners_uses_placeholder_team():
    text = (REPO_ROOT / ".github/CODEOWNERS").read_text()
    owners = {
        w
        for line in text.splitlines()
        if line and not line.startswith("#")
        for w in line.split()[1:]
    }
    assert owners and all(o.startswith("@your-org/") for o in owners)


def test_gitattributes_keeps_scripts_lf():
    text = (REPO_ROOT / ".gitattributes").read_text()
    assert "*.sh text eol=lf" in text and "*.duckdb binary" in text
