#!/usr/bin/env python3
"""Build or check the installable Codex plugin from the shared agent sources."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO / "plugins" / "knowledge-graph-data-agent"
PLUGIN_NAME = "knowledge-graph-data-agent"
GENERATOR = "scripts/build_codex_plugin.py"
MANIFEST_NAME = "MANIFEST.json"
MARKETPLACE = REPO / ".agents" / "plugins" / "marketplace.json"
MCP_SERVER_FILES = (
    "mcp_server/__init__.py",
    "mcp_server/__main__.py",
    "mcp_server/context_pack.py",
    "mcp_server/kgstore.py",
    "mcp_server/server.py",
    "mcp_server/staging.py",
    "mcp_server/tools.py",
)

sys.path.insert(0, str(REPO / "scripts"))
import build_plugin  # noqa: E402


def _included(path: str) -> bool:
    return path == "AGENTS.md" or path.startswith(
        (
            "skills/",
            "assets/",
            "agents/",
            "knowledge_graph/",
            "lib/spa/",
            "eval/",
            "config/",
            "scripts/",
        )
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_hashes(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"plugin bundle cannot contain symlinks: {path}")
        if path.is_file() and path.name != MANIFEST_NAME:
            result[path.relative_to(root).as_posix()] = _sha256(path)
    return result


def _plugin_metadata(repo: Path) -> dict[str, Any]:
    with (repo / "pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)["project"]
    return {
        "name": PLUGIN_NAME,
        "version": project["version"],
        "description": "Local-first analytics skills backed by a typed knowledge graph and guarded SQL.",
        "author": {
            "name": "Rajkumar Ravichandran",
            "url": "https://github.com/Rajkumar-Ravichandran",
        },
        "homepage": "https://github.com/Rajkumar-Ravichandran/knowledge-graph-data-agent",
        "repository": "https://github.com/Rajkumar-Ravichandran/knowledge-graph-data-agent",
        "license": project.get("license", {}).get("text", "MIT"),
        "keywords": ["data-agent", "knowledge-graph", "analytics", "sql", "local-first"],
        "skills": "./skills/",
        "interface": {
            "displayName": "Knowledge Graph Data Agent",
            "shortDescription": "Evidence-led analytics with guarded SQL",
            "longDescription": (
                "Use a local knowledge graph to resolve metrics, tables, filters, and joins "
                "before analysis. The bundle includes a synthetic offline example."
            ),
            "developerName": "Rajkumar Ravichandran",
            "category": "Developer Tools",
            "capabilities": [
                "Resolve warehouse metrics and tables",
                "Check SQL against knowledge graph contracts",
                "Investigate metric changes with evidence",
            ],
            "composerIcon": "./assets/knowledge-graph-data-agent.svg",
            "logo": "./assets/knowledge-graph-data-agent.svg",
            "defaultPrompt": [
                "Explain a metric from the local knowledge graph.",
                "Check this SQL against the graph contract.",
                "Investigate this metric change with evidence.",
            ],
        },
    }


def _render_readme() -> str:
    return """# Knowledge Graph Data Agent for Codex

This is an installable Codex plugin built from the repository's shared skills and local
runtime. It uses a typed knowledge graph to define metrics, tables, filters, and joins.

## Install

Add this GitHub repository as a Codex plugin marketplace. Then install
`knowledge-graph-data-agent` from that marketplace. The repository marketplace entry is
`.agents/plugins/marketplace.json`.

## Local use and limits

- The plugin starts a local, read-only MCP server over its bundled synthetic knowledge graph.
- The server hides draft-writing tools. It does not connect to a cloud API.
- The plugin requires a local executor. Hosted threads do not run its local MCP server.
- The bundle includes a synthetic Acme Support knowledge graph for offline practice.
- No API key is needed for the bundled example. Some optional skills can use external
  services only when you configure and invoke them.
- The plugin does not include a production database, credentials, or customer data.
- Review each skill before use. Skills can run local commands when the user requests them.
- The first CLI use may install the declared Python runtime dependencies.
- First MCP startup also installs the optional `mcp` dependency into the managed local Python environment.

The package is generated from `skills/`, `agents/`, `knowledge_graph/`, `src/spa/`, and
the approved runtime scripts. Do not edit this directory by hand. Run
`python scripts/build_codex_plugin.py` to rebuild it or pass `--check` to verify it.

`MANIFEST.json` lists each packaged file, its SHA-256 digest, and its source.
"""


def assemble(out: Path, repo: Path = REPO) -> dict[str, Any]:
    """Write a complete Codex bundle into a new or empty directory."""
    if out.is_symlink():
        raise ValueError(f"plugin output directory cannot be a symlink: {out}")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"plugin output directory must be empty: {out}")
    out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="kga-source-plugin-") as temp_name:
        source_bundle = Path(temp_name) / "source"
        source_manifest = build_plugin.assemble(source_bundle, repo)
        source_entries = source_manifest["files"]
        copied_sources: dict[str, str] = {}
        for relative, entry in source_entries.items():
            if not _included(relative):
                continue
            source = source_bundle / relative
            destination = out / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied_sources[relative] = entry["source"]

    for relative in (*MCP_SERVER_FILES, "scripts/spa-mcp"):
        source = repo / relative
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"required MCP source is missing or unsafe: {relative}")
        destination = out / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if relative == "scripts/spa-mcp":
            destination.chmod(0o755)
        copied_sources[relative] = relative

    mcp_config = {
        "mcpServers": {
            "spa_kg": {
                "command": "bash",
                "args": ["./scripts/spa-mcp"],
                "cwd": ".",
            }
        }
    }
    mcp_path = out / ".mcp.json"
    mcp_path.write_text(json.dumps(mcp_config, indent=2) + "\n", encoding="utf-8")
    copied_sources[".mcp.json"] = "generated"

    metadata = _plugin_metadata(repo)
    metadata["mcpServers"] = "./.mcp.json"
    metadata_path = out / ".codex-plugin" / "plugin.json"
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    copied_sources[metadata_path.relative_to(out).as_posix()] = "generated"

    readme_path = out / "README.md"
    readme_path.write_text(_render_readme(), encoding="utf-8")
    copied_sources["README.md"] = "generated"

    manifest = {
        "schema_version": 1,
        "generated_by": GENERATOR,
        "name": PLUGIN_NAME,
        "version": metadata["version"],
        "files": {
            relative: {"sha256": _sha256(out / relative), "source": copied_sources[relative]}
            for relative in sorted(copied_sources)
        },
    }
    (out / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _read_manifest(out: Path) -> dict[str, Any]:
    manifest_path = out / MANIFEST_NAME
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError(f"plugin bundle manifest is missing or unsafe: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read plugin bundle manifest: {manifest_path}") from exc
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("generated_by") != GENERATOR
        or manifest.get("name") != PLUGIN_NAME
        or not isinstance(files, dict)
    ):
        raise ValueError(f"plugin bundle manifest has an unsupported format: {manifest_path}")
    for relative, entry in files.items():
        path = PurePosixPath(relative) if isinstance(relative, str) else PurePosixPath("..")
        if (
            path.is_absolute()
            or not path.parts
            or ".." in path.parts
            or not isinstance(entry, dict)
            or not isinstance(entry.get("source"), str)
            or not isinstance(entry.get("sha256"), str)
            or len(entry["sha256"]) != 64
            or any(char not in "0123456789abcdef" for char in entry["sha256"])
        ):
            raise ValueError(f"plugin bundle manifest has an invalid file entry: {relative!r}")
    return manifest


def _validate_existing_output(out: Path) -> None:
    manifest = _read_manifest(out)
    expected = {relative: entry["sha256"] for relative, entry in manifest["files"].items()}
    actual = _file_hashes(out)
    if set(actual) != set(expected):
        raise ValueError("refusing to replace plugin bundle with unmanaged files")
    if actual != expected:
        raise ValueError("refusing to replace edited plugin bundle files")


def _expected_tree(repo: Path) -> tuple[Path, dict[str, str]]:
    temp = Path(tempfile.mkdtemp(prefix="kga-codex-plugin-"))
    stage = temp / "bundle"
    try:
        manifest = assemble(stage, repo)
        hashes = {relative: entry["sha256"] for relative, entry in manifest["files"].items()}
        return temp, hashes
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise


def check(out: Path = DEFAULT_OUT, repo: Path = REPO) -> None:
    if out.is_symlink() or not out.is_dir():
        raise ValueError(f"Codex plugin bundle is missing or unsafe: {out}")
    temp, expected = _expected_tree(repo)
    try:
        manifest = _read_manifest(out)
        actual = _file_hashes(out)
        listed = {relative: entry["sha256"] for relative, entry in manifest["files"].items()}
        if actual != listed or listed != expected:
            raise ValueError("Codex plugin bundle differs from its sources; run the builder")
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def build(out: Path = DEFAULT_OUT, repo: Path = REPO) -> dict[str, Any]:
    out = Path(out).absolute()
    if out.is_symlink() or out.parent.is_symlink():
        raise ValueError(f"plugin output path cannot contain a symlink: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".kga-codex-plugin-build-", dir=out.parent))
    staged = temp / "bundle"
    backup = temp / "previous"
    try:
        manifest = assemble(staged, repo)
        if out.exists():
            if not out.is_dir():
                raise ValueError(f"plugin output path is not a directory: {out}")
            _validate_existing_output(out)
            out.rename(backup)
        try:
            staged.rename(out)
        except OSError:
            if backup.exists() and not out.exists():
                backup.rename(out)
            raise
        if backup.exists():
            shutil.rmtree(backup)
        return manifest
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT, help="Codex plugin output directory"
    )
    parser.add_argument("--check", action="store_true", help="check output without writing")
    args = parser.parse_args(argv)
    try:
        if args.check:
            check(args.out, REPO)
            print("Codex plugin bundle matches its sources.")
        else:
            manifest = build(args.out, REPO)
            print(f"built {args.out}: {len(manifest['files'])} files")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"build_codex_plugin: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
