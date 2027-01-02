"""The installable Codex plugin must match the shared skill and runtime sources."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))


def _load_builder():
    path = REPO / "scripts" / "build_codex_plugin.py"
    spec = importlib.util.spec_from_file_location("build_codex_plugin_test", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


builder = _load_builder()


def _tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    output = tmp_path_factory.mktemp("codex-plugin") / builder.PLUGIN_NAME
    manifest = builder.assemble(output)
    return output, manifest


def test_bundle_has_codex_manifest_and_complete_shared_skills(bundle):
    output, manifest = bundle
    plugin = json.loads((output / ".codex-plugin" / "plugin.json").read_text("utf-8"))
    assert plugin["name"] == builder.PLUGIN_NAME
    assert plugin["skills"] == "./skills/"
    assert (output / "scripts" / "spa").is_file()
    assert (output / "scripts" / "spa-python").is_file()
    assert (output / "knowledge_graph" / "SCHEMA.md").is_file()
    assert (output / "lib" / "spa" / "cli.py").is_file()
    assert (output / "mcp_server" / "server.py").is_file()
    assert (output / "scripts" / "spa-mcp").stat().st_mode & 0o111
    mcp_config = json.loads((output / ".mcp.json").read_text("utf-8"))
    assert mcp_config["mcpServers"]["spa_kg"] == {
        "command": "bash",
        "args": ["./scripts/spa-mcp"],
        "cwd": ".",
    }
    assert plugin["mcpServers"] == "./.mcp.json"
    assert "requires_local_executor" not in plugin
    assert plugin["interface"]["capabilities"] == [
        "Resolve warehouse metrics and tables",
        "Check SQL against knowledge graph contracts",
        "Investigate metric changes with evidence",
    ]
    for icon_field in ("composerIcon", "logo"):
        icon_path = plugin["interface"][icon_field].removeprefix("./")
        assert (output / icon_path).is_file()
    assert not (output / ".claude-plugin" / "plugin.json").exists()
    for source in (REPO / "skills").glob("*/SKILL.md"):
        target = output / "skills" / source.parent.name / "SKILL.md"
        assert target.read_bytes() == source.read_bytes()
    assert len(manifest["files"]) > 100


def test_manifest_hashes_match_every_packaged_file(bundle):
    output, manifest = bundle
    actual = _tree(output)
    actual.pop(builder.MANIFEST_NAME)
    expected = {path: entry["sha256"] for path, entry in manifest["files"].items()}
    assert actual == expected
    assert json.loads((output / builder.MANIFEST_NAME).read_text("utf-8")) == manifest


def test_codex_marketplace_entry_resolves_to_the_plugin_bundle():
    marketplace = json.loads(builder.MARKETPLACE.read_text("utf-8"))
    entry = marketplace["plugins"][0]
    assert entry["name"] == builder.PLUGIN_NAME
    assert entry["source"]["path"] == "./plugins/knowledge-graph-data-agent"
    assert (REPO / entry["source"]["path"] / ".codex-plugin" / "plugin.json").is_file()
    assert entry["policy"] == {"installation": "AVAILABLE", "authentication": "ON_USE"}
    assert entry["category"]


def test_build_is_deterministic(bundle, tmp_path: Path):
    output, _ = bundle
    second = tmp_path / builder.PLUGIN_NAME
    builder.assemble(second)
    assert _tree(second) == _tree(output)


def test_build_refuses_to_overwrite_unmanaged_output(tmp_path: Path):
    output = tmp_path / builder.PLUGIN_NAME
    output.mkdir()
    marker = output / "personal-note.txt"
    marker.write_text("keep this file", encoding="utf-8")
    with pytest.raises(ValueError, match="plugin bundle manifest is missing or unsafe"):
        builder.build(output)
    assert marker.read_text("utf-8") == "keep this file"


def test_build_refuses_to_replace_edited_generated_file(tmp_path: Path):
    output = tmp_path / builder.PLUGIN_NAME
    builder.build(output)
    target = output / "skills" / "sql" / "SKILL.md"
    original = target.read_text("utf-8")
    target.write_text(original + "\nlocal change\n", encoding="utf-8")
    with pytest.raises(ValueError, match="refusing to replace edited plugin bundle files"):
        builder.build(output)
    assert "local change" in target.read_text("utf-8")


def test_check_detects_bundle_tampering(tmp_path: Path):
    output = tmp_path / builder.PLUGIN_NAME
    builder.build(output)
    target = output / "README.md"
    target.write_text(target.read_text("utf-8") + "\nchanged\n", encoding="utf-8")
    with pytest.raises(ValueError, match="differs from its sources"):
        builder.check(output)


def test_bundle_excludes_secrets_and_local_runtime_data(bundle):
    output, _ = bundle
    forbidden_names = {".env", ".env.local", "ground_truth.json", ".DS_Store"}
    forbidden_suffixes = {".duckdb", ".duckdb-wal", ".pyc", ".pyo"}
    for path in output.rglob("*"):
        assert path.name not in forbidden_names, path
        assert not path.name.startswith(".env."), path
        assert path.suffix not in forbidden_suffixes, path
        assert not path.is_symlink(), path


def test_codex_plugin_mcp_launcher_forces_local_read_only_mode():
    launcher = (REPO / "scripts" / "spa-mcp").read_text("utf-8")
    assert "SPA_EXTRAS=mcp" in launcher
    assert 'SPA_KG_ROOT="$root/knowledge_graph"' in launcher
    assert "-m mcp_server --read-only" in launcher


def test_generated_plugin_runs_read_only_mcp_tools_over_stdio(bundle, tmp_path):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    output, _manifest = bundle
    env = dict(os.environ)
    env["SPA_HOME"] = str(tmp_path / "spa")
    env["SPA_PYTHON"] = sys.executable
    params = StdioServerParameters(
        command="bash",
        args=["./scripts/spa-mcp"],
        cwd=str(output),
        env=env,
    )

    async def exercise() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                names = {tool.name for tool in listed.tools}
                assert "kg_search" in names
                assert "kg_explain_path" in names
                assert "kg_stage_draft" not in names
                result = await session.call_tool("kg_search", {"query": "fcr_rate"})
                is_error = getattr(result, "is_error", getattr(result, "isError", False))
                assert not is_error
                assert any("fcr_rate" in item.text for item in result.content)

    asyncio.run(exercise())
