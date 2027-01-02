#!/usr/bin/env python3
"""Assemble the distributable plugin bundle in plugin/ from the repository sources.

plugin/ is build output. Never edit it by hand: change the source and rebuild. The build
is deterministic (sorted walk, no timestamps), so rebuilding unchanged sources produces
byte-identical files, and scripts/check_plugin_parity.py can detect drift by rebuilding
into a temporary directory and comparing hashes.

What goes in:

| Source | Bundle |
|---|---|
| `.claude-plugin/plugin.json` | `.claude-plugin/plugin.json` |
| `AGENTS.md`, `CLAUDE.md` | same |
| `skills/`, `agents/`, `commands/`, `hooks/` | same |
| `AGENTS.md` (trimmed) | `hooks/routing-core.md` |
| `knowledge_graph/` (all of it, including `log/`) | `knowledge_graph/` |
| `src/spa/` | `lib/spa/` |
| `eval/` without tests and results | `eval/` |
| `config/*.yaml` | `config/` |
| runtime scripts that exist | `scripts/` |
| generated | `scripts/spa-python`, `scripts/spa`, `scripts/pyproject.toml`, `README.md`, `plugin-extended-metadata.json`, `MANIFEST.json` |

Usage::

    python scripts/build_plugin.py                 # rebuild plugin/
    python scripts/build_plugin.py --out /tmp/b    # build somewhere else
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from build_routing_core import render as render_routing_core  # noqa: E402

DEFAULT_OUT = REPO / "plugin"
MANIFEST_NAME = "MANIFEST.json"

# (source, destination, required). Directories are copied recursively.
TREES: tuple[tuple[str, str, bool], ...] = (
    (".claude-plugin/plugin.json", ".claude-plugin/plugin.json", True),
    ("AGENTS.md", "AGENTS.md", False),
    ("CLAUDE.md", "CLAUDE.md", False),
    ("skills", "skills", True),
    ("assets", "assets", False),
    ("agents", "agents", False),
    ("commands", "commands", True),
    ("hooks", "hooks", False),
    ("knowledge_graph", "knowledge_graph", True),
    ("src/spa", "lib/spa", True),
    ("eval", "eval", False),
    ("config/palette.yaml", "config/palette.yaml", False),
    ("config/warehouse.yaml", "config/warehouse.yaml", False),
)

# Scripts the skills or the CLI call at runtime. Missing ones are recorded, not fatal,
# so the bundle can be built while other parts of the template are still being written.
RUNTIME_SCRIPTS: tuple[str, ...] = (
    "scan_sensitive.py",
    "slack_bridge.py",
    "pr_review_sweep.py",
    "voc_query.py",
    "voc_setup.sh",
    "crawl_github.py",
    "check_freshness.py",
)

# Path prefixes (relative to the source tree root) left out of the bundle.
EXCLUDE_PREFIXES: dict[str, tuple[str, ...]] = {
    "eval": ("tests/", "results/", "output/"),
    "hooks": ("routing-core.md",),
}
EXCLUDE_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache", ".DS_Store", ".ipynb_checkpoints"}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".duckdb", ".duckdb.wal")
EXCLUDE_FILES = {"ground_truth.json"}

# Bundle files rendered from sources rather than copied (source path -> bundle path).
RENDERED = {"AGENTS.md": "hooks/routing-core.md"}

EXECUTABLE = 0o755
REGULAR = 0o644


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _excluded(rel: str, prefixes: tuple[str, ...]) -> bool:
    parts = rel.split("/")
    if any(p in EXCLUDE_NAMES for p in parts):
        return True
    if parts[-1] in EXCLUDE_FILES or parts[-1].endswith(EXCLUDE_SUFFIXES):
        return True
    return any(rel == p.rstrip("/") or rel.startswith(p) for p in prefixes)


def _iter_tree(src: Path, prefixes: tuple[str, ...]) -> list[tuple[Path, str]]:
    files = []
    for path in sorted(src.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"plugin source cannot contain symlinks: {path}")
        if not path.is_file():
            continue
        rel = path.relative_to(src).as_posix()
        if not _excluded(rel, prefixes):
            files.append((path, rel))
    return files


class Bundle:
    """Collects files for the bundle and records where each came from."""

    def __init__(self, out: Path):
        self.out = out
        self.sources: dict[str, str] = {}

    def copy(self, src: Path, dest_rel: str, source_rel: str) -> None:
        dest = self.out / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        executable = bool(src.stat().st_mode & 0o111)
        dest.chmod(EXECUTABLE if executable else REGULAR)
        self.sources[dest_rel] = source_rel

    def write(self, dest_rel: str, text: str, executable: bool = False) -> None:
        dest = self.out / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        dest.chmod(EXECUTABLE if executable else REGULAR)
        self.sources[dest_rel] = "generated"


# --- generated files -------------------------------------------------------------------

LAUNCHER = r"""#!/usr/bin/env bash
# Python runtime for the plugin bundle. Generated by scripts/build_plugin.py.
#
# The bundle ships the library as lib/spa and the knowledge graph next to it. This
# launcher creates one virtual environment outside the plugin directory (so a plugin
# upgrade does not discard it), installs the dependencies listed in
# scripts/pyproject.toml, and runs Python with lib/ on the import path.
#
#   SPA_PYTHON   use this interpreter instead of the managed environment
#   SPA_VENV     environment location (default $SPA_HOME/venv, SPA_HOME default ~/.spa)
#   SPA_EXTRAS   comma-separated optional dependency groups to install (for example stats)
#   SPA_KG_ROOT  knowledge graph to read (default: the bundled one)
#   Bytecode is cached under $SPA_HOME/pycache, never inside the plugin directory.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="${CLAUDE_PLUGIN_ROOT:-$(dirname "$here")}"
spa_home="${SPA_HOME:-$HOME/.spa}"
venv="${SPA_VENV:-$spa_home/venv}"
extras="${SPA_EXTRAS:-}"

export PYTHONPATH="$root/lib${PYTHONPATH:+:$PYTHONPATH}"
export SPA_KG_ROOT="${SPA_KG_ROOT:-$root/knowledge_graph}"
# Keep bytecode out of the plugin directory so the installed bundle stays unmodified.
export PYTHONPYCACHEPREFIX="${PYTHONPYCACHEPREFIX:-$spa_home/pycache}"

is_supported_python() {
  command -v "$1" >/dev/null 2>&1 && \
    "$1" -c 'import sys; sys.exit(0 if (3, 13) <= sys.version_info[:2] < (3, 16) else 1)' \
      >/dev/null 2>&1
}

if [ -n "${SPA_PYTHON:-}" ]; then
  if ! is_supported_python "$SPA_PYTHON"; then
    echo "spa-python: Python 3.13–3.15 is required (set SPA_PYTHON to a supported interpreter)." >&2
    exit 127
  fi
  exec "$SPA_PYTHON" "$@"
fi

want="$(cat "$here/pyproject.toml" | cksum | awk '{print $1}')-$extras"
stamp="$venv/.spa-runtime"

if [ ! -x "$venv/bin/python" ] || [ "$(cat "$stamp" 2>/dev/null || true)" != "$want" ]; then
  if [ ! -x "$venv/bin/python" ] || ! is_supported_python "$venv/bin/python"; then
    base=""
    for candidate in python3.15 python3.14 python3.13 python3; do
      if is_supported_python "$candidate"; then
        base="$(command -v "$candidate")"
        break
      fi
    done
    if [ -z "$base" ]; then
      echo "spa-python: Python 3.13–3.15 is required (set SPA_PYTHON to use a supported interpreter)." >&2
      exit 127
    fi
    if [ -x "$venv/bin/python" ]; then
      echo "spa-python: replacing an incompatible environment at $venv" >&2
      "$base" -m venv --clear "$venv" >&2
    else
      echo "spa-python: preparing $venv (first run, or dependencies changed)" >&2
      "$base" -m venv "$venv" >&2
    fi
  fi
  "$venv/bin/python" - "$here/pyproject.toml" "$extras" > "$venv/.spa-requirements.txt" <<'PY'
import sys
import tomllib

with open(sys.argv[1], "rb") as fh:
    project = tomllib.load(fh)["project"]
deps = list(project.get("dependencies", []))
groups = project.get("optional-dependencies", {})
for name in filter(None, (g.strip() for g in sys.argv[2].split(","))):
    if name not in groups:
        sys.exit(f"spa-python: unknown dependency group {name!r}; known: {sorted(groups)}")
    deps.extend(groups[name])
print("\n".join(deps))
PY
  "$venv/bin/python" -m pip install --quiet --disable-pip-version-check \
    -r "$venv/.spa-requirements.txt" >&2
  printf '%s' "$want" > "$stamp"
fi

exec "$venv/bin/python" "$@"
"""

CLI_WRAPPER = r"""#!/usr/bin/env bash
# The `spa` command for a plugin install. Generated by scripts/build_plugin.py.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$here/spa-python" -c 'import sys; sys.argv[0] = "spa"; from spa.cli import main; sys.exit(main())' "$@"
"""


def _toml_list(values: list[str]) -> str:
    if not values:
        return "[]"
    return "[\n" + "".join(f"    {json.dumps(v)},\n" for v in values) + "]"


def render_pyproject(repo: Path) -> str:
    with (repo / "pyproject.toml").open("rb") as fh:
        project = tomllib.load(fh)["project"]
    lines = [
        "# Runtime dependencies for the plugin bundle, read by scripts/spa-python.",
        "# Generated from the repository pyproject.toml by scripts/build_plugin.py.",
        "[project]",
        'name = "spa-plugin-runtime"',
        f"version = {json.dumps(project.get('version', '0.0.0'))}",
        f"requires-python = {json.dumps(project.get('requires-python', '>=3.13,<3.16'))}",
        f"dependencies = {_toml_list(list(project.get('dependencies', [])))}",
    ]
    groups = {k: v for k, v in project.get("optional-dependencies", {}).items() if k != "dev"}
    if groups:
        lines += ["", "[project.optional-dependencies]"]
        lines += [f"{name} = {_toml_list(list(groups[name]))}" for name in sorted(groups)]
    return "\n".join(lines) + "\n"


def _names(out: Path, sub: str, pattern: str) -> list[str]:
    base = out / sub
    if not base.is_dir():
        return []
    if pattern == "dir":
        return sorted(p.name for p in base.iterdir() if (p / "SKILL.md").is_file())
    return sorted(p.stem for p in base.glob(pattern))


def render_metadata(out: Path, plugin: dict) -> str:
    meta = {
        "schema_version": 1,
        "name": plugin.get("name"),
        "version": plugin.get("version"),
        "description": plugin.get("description"),
        "license": plugin.get("license"),
        "agent_type": "cli-agent",
        "plugin_type": "code-context",
        "owners": [],
        "support": {"issues": "", "chat": ""},
        "tags": {
            "domain": ["support-operations", "data-analysis"],
            "lifecycle": ["operate", "monitor", "measure"],
            "technology": ["python", "sql", "duckdb", "markdown-knowledge-graph"],
        },
        "entry_points": {
            "commands": _names(out, "commands", "*.md"),
            "skills": _names(out, "skills", "dir"),
            "agents": _names(out, "agents", "*.md"),
        },
        "runtime": {
            "launcher": "scripts/spa-python",
            "cli": "scripts/spa",
            "requires_python": ">=3.13,<3.16",
            "dependencies": "scripts/pyproject.toml",
        },
        "generated_by": "scripts/build_plugin.py",
        "_note": "Fill owners and support before publishing to a catalogue.",
    }
    return json.dumps(meta, indent=2, sort_keys=False) + "\n"


def render_readme(out: Path, plugin: dict, missing: list[str]) -> str:
    skills = _names(out, "skills", "dir")
    commands = _names(out, "commands", "*.md")
    agents = _names(out, "agents", "*.md")
    lines = [
        f"# {plugin.get('name', 'plugin')} (plugin bundle)",
        "",
        "> Generated by `scripts/build_plugin.py`. Do not edit files in this directory; change",
        "> the repository sources and rebuild. Run `scripts/check_plugin_parity.py --strict`",
        "> locally to detect drift from the sources.",
        "",
        plugin.get("description", ""),
        "",
        "## Install",
        "",
        "Add the repository as a plugin marketplace in your agent client, then install this",
        "plugin from it. The marketplace file is `.claude-plugin/marketplace.json` at the",
        "repository root.",
        "",
        "## Runtime",
        "",
        "- `scripts/spa-python` creates a virtual environment in `$SPA_HOME/venv` (default",
        "  `~/.spa/venv`) on first use and runs Python with `lib/` on the import path.",
        "- `scripts/spa` runs the `spa` command line through that launcher, for example",
        '  `"${CLAUDE_PLUGIN_ROOT}/scripts/spa" kg validate`.',
        "- `SPA_EXTRAS=stats` (comma-separated) installs optional dependency groups.",
        "- The bundled knowledge graph is used unless `SPA_KG_ROOT` points elsewhere.",
        "",
        "## Contents",
        "",
        f"- Skills ({len(skills)}): " + ", ".join(f"`{s}`" for s in skills),
        f"- Commands ({len(commands)}): " + ", ".join(f"`/{c}`" for c in commands),
        f"- Subagents ({len(agents)}): " + ", ".join(f"`{a}`" for a in agents),
        "- `hooks/`: session start, mutating-SQL guard, and `routing-core.md` (trimmed AGENTS.md)",
        "- `knowledge_graph/`: the full knowledge graph, including `log/` (data incidents and",
        "  findings)",
        "- `lib/spa/`: the Python library and CLI",
        "- `eval/`: the golden prompt set and runner",
        "",
        "`MANIFEST.json` lists every file with its SHA-256 and source path.",
    ]
    if missing:
        lines += [
            "",
            "## Not bundled in this build",
            "",
            "These optional sources did not exist when the bundle was built:",
            "",
        ]
        lines += [f"- `{m}`" for m in missing]
    return "\n".join(lines) + "\n"


# --- build -----------------------------------------------------------------------------


def assemble(out: Path, repo: Path = REPO) -> dict:
    """Write the bundle into an empty directory ``out`` and return the manifest."""
    out.mkdir(parents=True, exist_ok=True)
    bundle = Bundle(out)
    missing: list[str] = []

    for src_rel, dest_rel, required in TREES:
        src = repo / src_rel
        if src.is_symlink():
            raise ValueError(f"plugin source cannot contain symlinks: {src}")
        if not src.exists():
            if required:
                raise FileNotFoundError(f"required source missing: {src_rel}")
            missing.append(src_rel)
            continue
        if src.is_file():
            bundle.copy(src, dest_rel, src_rel)
            continue
        prefixes = EXCLUDE_PREFIXES.get(src_rel, ())
        for path, rel in _iter_tree(src, prefixes):
            bundle.copy(path, f"{dest_rel}/{rel}", f"{src_rel}/{rel}")

    for name in RUNTIME_SCRIPTS:
        src = repo / "scripts" / name
        if src.is_symlink():
            raise ValueError(f"plugin source cannot contain symlinks: {src}")
        if src.is_file():
            bundle.copy(src, f"scripts/{name}", f"scripts/{name}")
        else:
            missing.append(f"scripts/{name}")

    agents_md = repo / "AGENTS.md"
    if agents_md.is_file():
        bundle.write("hooks/routing-core.md", render_routing_core(agents_md.read_text("utf-8")))

    plugin = json.loads((repo / ".claude-plugin" / "plugin.json").read_text("utf-8"))
    bundle.write("scripts/spa-python", LAUNCHER, executable=True)
    bundle.write("scripts/spa", CLI_WRAPPER, executable=True)
    bundle.write("scripts/pyproject.toml", render_pyproject(repo))
    bundle.write("plugin-extended-metadata.json", render_metadata(out, plugin))
    bundle.write("README.md", render_readme(out, plugin, missing))

    manifest = {
        "generated_by": "scripts/build_plugin.py",
        "name": plugin.get("name"),
        "version": plugin.get("version"),
        "not_bundled": sorted(missing),
        "files": {
            rel: {"sha256": sha256(out / rel), "source": bundle.sources[rel]}
            for rel in sorted(bundle.sources)
        },
    }
    (out / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def build(out: Path = DEFAULT_OUT, repo: Path = REPO) -> dict:
    """Rebuild ``out`` from scratch. Builds in a sibling temp dir, then swaps it in."""
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".plugin-build-", dir=out.parent))
    try:
        manifest = assemble(tmp / "bundle", repo)
        if out.exists():
            shutil.rmtree(out)
        (tmp / "bundle").rename(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="bundle directory")
    args = ap.parse_args(argv)
    try:
        manifest = build(args.out)
    except FileNotFoundError as exc:
        print(f"build_plugin: {exc}", file=sys.stderr)
        return 2
    print(f"built {args.out}: {len(manifest['files'])} files")
    for item in manifest["not_bundled"]:
        print(f"  not bundled (missing source): {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
