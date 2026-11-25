#!/usr/bin/env python3
"""Fail when plugin/ drifts from its sources or a skill or command points at nothing.

Checks:

1. **Drift.** Rebuild the bundle into a temporary directory with scripts/build_plugin.py
   and compare every file's SHA-256 with plugin/. Any missing, extra or changed file fails.
   ``--bundle-only`` instead checks plugin/ against its own MANIFEST.json (useful in an
   installed copy where the sources are absent).
2. **Routing core.** hooks/routing-core.md must match what scripts/build_routing_core.py
   generates from AGENTS.md (skipped while hooks/routing-core.md does not exist).
3. **References.** Every repository path, ``spa`` subcommand, ``spa.*`` Python module and
   ``/spa-*`` slash command named in code spans of skills/*/SKILL.md and commands/*.md
   must exist.

A missing reference that docs/MAINTAINER_SCOPE.md lists as planned work is reported as
*pending* (a warning) so the check is usable while the template is being built. Pass
``--strict`` to treat pending references as failures.

Exit status: 0 clean (warnings allowed), 1 on any failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import build_plugin  # noqa: E402
import build_routing_core  # noqa: E402

PATH_ROOTS = (
    "skills",
    "scripts",
    "agents",
    "commands",
    "hooks",
    "knowledge_graph",
    "config",
    "eval",
    "src",
    "docs",
    "tests",
    "plugin",
    "mcp_server",
    "graph",
)
_PATH = re.compile(
    r"(?<![\w./$}-])((?:" + "|".join(re.escape(r) for r in PATH_ROOTS) + r")/[A-Za-z0-9_./-]*)"
)
_PLACEHOLDER_NEXT = set("<{*$[")
_MODULE = re.compile(r"(?:\bfrom\s+|\bimport\s+|-m\s+)(spa(?:\.[A-Za-z_]\w*)+)")
_DOTTED = re.compile(r"spa(?:\.[A-Za-z_]\w*)+")
_CLI = re.compile(r"(?:^|[\s`;|&(]|scripts/)spa[ \t]+([a-z][a-z0-9-]*)(?:[ \t]+([a-z][a-z0-9-]*))?")
_SLASH = re.compile(r"(?:^|[\s`(])/(spa(?:-[a-z0-9]+)*)\b")
_FENCE = re.compile(r"^\s*(```|~~~).*?$(.*?)^\s*\1\s*$", re.MULTILINE | re.DOTALL)
_INLINE = re.compile(r"`([^`\n]+)`")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"ok": self.ok, "errors": self.errors, "pending": self.pending, "notes": self.notes}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): _sha(p)
        for p in sorted(root.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


# --- 1. drift --------------------------------------------------------------------------


def compare_trees(expected: dict[str, str], actual: dict[str, str]) -> list[str]:
    problems = []
    for rel in sorted(expected.keys() - actual.keys()):
        problems.append(f"drift: plugin/{rel} missing (rebuild with scripts/build_plugin.py)")
    for rel in sorted(actual.keys() - expected.keys()):
        problems.append(f"drift: plugin/{rel} is not produced by the build (hand-added?)")
    for rel in sorted(expected.keys() & actual.keys()):
        if expected[rel] != actual[rel]:
            problems.append(f"drift: plugin/{rel} differs from its source (hand-edited or stale)")
    return problems


def check_drift(repo: Path, bundle: Path) -> list[str]:
    if not bundle.is_dir():
        return [f"drift: {bundle} does not exist; run scripts/build_plugin.py"]
    with tempfile.TemporaryDirectory(prefix="plugin-parity-") as tmp:
        fresh = Path(tmp) / "bundle"
        build_plugin.assemble(fresh, repo)
        return compare_trees(_files(fresh), _files(bundle))


def check_manifest(bundle: Path) -> list[str]:
    manifest_path = bundle / build_plugin.MANIFEST_NAME
    if not manifest_path.is_file():
        return [f"drift: {manifest_path} missing"]
    manifest = json.loads(manifest_path.read_text("utf-8"))
    expected = {rel: entry["sha256"] for rel, entry in manifest.get("files", {}).items()}
    actual = _files(bundle)
    actual.pop(build_plugin.MANIFEST_NAME, None)
    return compare_trees(expected, actual)


# --- 2. routing core -------------------------------------------------------------------


def check_routing_core(repo: Path) -> tuple[list[str], list[str]]:
    target = repo / "hooks" / "routing-core.md"
    source = repo / "AGENTS.md"
    if not source.is_file():
        return [], ["routing core: AGENTS.md missing; skipped"]
    if not target.is_file():
        return [], ["routing core: hooks/routing-core.md not generated yet; skipped"]
    expected = build_routing_core.render(source.read_text("utf-8"))
    if target.read_text("utf-8") != expected:
        return [
            "routing core: hooks/routing-core.md is stale; run scripts/build_routing_core.py"
        ], []
    return [], []


# --- 3. references ---------------------------------------------------------------------


def code_spans(text: str) -> list[str]:
    """Fenced blocks and inline code: the places a skill names files and commands."""
    spans = [m.group(2) for m in _FENCE.finditer(text)]
    prose = _FENCE.sub("", text)
    spans += _INLINE.findall(prose)
    return spans


def extract_paths(span: str) -> list[str]:
    """Repository paths in a code span. Placeholder paths are cut at the placeholder."""
    found = []
    for m in _PATH.finditer(span):
        path = m.group(1)
        nxt = span[m.end() : m.end() + 1]
        if nxt and nxt in _PLACEHOLDER_NEXT:
            path = path[: path.rfind("/") + 1] if "/" in path else path
        path = path.rstrip(".")
        if path:
            found.append(path)
    return found


def extract_modules(span: str) -> list[str]:
    """Modules imported or run with ``-m``, or an inline span that is just a dotted name."""
    found = _MODULE.findall(span)
    if _DOTTED.fullmatch(span.strip()):
        found.append(span.strip())
    return found


def extract_cli(span: str) -> list[tuple[str, str | None]]:
    calls = []
    for line in span.splitlines():
        for m in _CLI.finditer(line):
            calls.append((m.group(1), m.group(2)))
    return calls


def extract_slash_commands(text: str) -> list[str]:
    return [m.group(1) for m in _SLASH.finditer(text)]


def _module_file(repo: Path, parts: list[str]) -> Path | None:
    base = repo / "src" / Path(*parts)
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def module_exists(repo: Path, module: str) -> bool:
    """A module, or an attribute defined at the top level of its parent module."""
    parts = module.split(".")
    if _module_file(repo, parts):
        return True
    parent = _module_file(repo, parts[:-1]) if len(parts) > 2 else None
    if parent is None:
        return False
    name = re.escape(parts[-1])
    pattern = rf"^(?:def|class)\s+{name}\b|^{name}\s*[:=]|^from\s+\S+\s+import\s+.*\b{name}\b"
    return re.search(pattern, parent.read_text("utf-8"), re.MULTILINE) is not None


def _planned_text(repo: Path) -> str:
    texts = []
    scope = repo / "docs" / "MAINTAINER_SCOPE.md"
    if scope.is_file():
        texts.append(scope.read_text("utf-8"))
    return "\n".join(texts)


def _is_planned(planned: str, path: str) -> bool:
    """True when docs/MAINTAINER_SCOPE.md names the path, its tail, or its file name."""
    trimmed = path.rstrip("/")
    parts = trimmed.split("/")
    candidates = {trimmed, "/".join(parts[1:])}
    stem = parts[-1].rsplit(".", 1)[0]
    if len(stem) >= 4:
        candidates.add(parts[-1])
        candidates.add(stem)
    return any(c and re.search(rf"(?<![\w-]){re.escape(c)}(?![\w-])", planned) for c in candidates)


_CLI_TREE = r"""
import argparse, json, sys
from spa.cli import build_parser

def walk(parser, depth):
    out = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                out[name] = walk(sub, depth + 1) if depth < 2 else {}
    return out

json.dump(walk(build_parser(), 1), sys.stdout)
"""


class Cli:
    """The ``spa`` command tree (two levels), read from ``spa.cli.build_parser()``."""

    def __init__(self, repo: Path):
        self.repo = repo
        self.available = (repo / "src" / "spa" / "cli.py").is_file()

    @property
    @cache  # noqa: B019 - one instance per check run
    def tree(self) -> dict | None:
        if not self.available:
            return None
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
        try:
            proc = subprocess.run(
                [sys.executable, "-c", _CLI_TREE],
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
                cwd=self.repo,
            )
            return json.loads(proc.stdout) if proc.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return None

    def choices(self, *path: str) -> frozenset[str] | None:
        node = self.tree
        if node is None:
            return None
        for part in path:
            node = node.get(part, {})
        return frozenset(node)


def reference_files(repo: Path) -> list[Path]:
    files = sorted((repo / "skills").glob("*/SKILL.md")) if (repo / "skills").is_dir() else []
    if (repo / "commands").is_dir():
        files += sorted((repo / "commands").glob("*.md"))
    return files


def _not_bundled(path: str) -> bool:
    if path in build_plugin.RENDERED.values():
        return False
    for src_rel, _dest, _required in build_plugin.TREES:
        prefixes = build_plugin.EXCLUDE_PREFIXES.get(src_rel, ())
        if path.startswith(src_rel + "/"):
            rel = path[len(src_rel) + 1 :]
            return any(rel.startswith(p) or rel == p.rstrip("/") for p in prefixes)
    return False


def check_references(
    repo: Path, files: list[Path] | None = None
) -> tuple[list[str], list[str], list[str]]:
    """Return (errors, pending, notes) for the references in ``files``."""
    errors: list[str] = []
    pending: list[str] = []
    notes: list[str] = []
    planned = _planned_text(repo)
    cli = Cli(repo)
    commands_dir = repo / "commands"

    for file in files if files is not None else reference_files(repo):
        rel = file.relative_to(repo).as_posix() if file.is_relative_to(repo) else str(file)
        text = file.read_text("utf-8")
        seen: set[str] = set()
        for span in code_spans(text):
            for path in extract_paths(span):
                if path in seen:
                    continue
                seen.add(path)
                if (repo / path).exists():
                    if _not_bundled(path):
                        notes.append(f"{rel}: {path} exists in the repository but is not bundled")
                    continue
                msg = f"{rel}: references missing path {path}"
                (pending if _is_planned(planned, path) else errors).append(msg)
            for module in extract_modules(span):
                if module in seen:
                    continue
                seen.add(module)
                if module_exists(repo, module):
                    continue
                msg = f"{rel}: references missing module {module}"
                path = "src/" + module.replace(".", "/") + ".py"
                (pending if _is_planned(planned, path) else errors).append(msg)
            for sub, subsub in extract_cli(span):
                key = f"spa {sub} {subsub or ''}".strip()
                if key in seen:
                    continue
                seen.add(key)
                top = cli.choices()
                if top is None:
                    pending.append(f"{rel}: cannot verify `spa {sub}` (spa CLI not available yet)")
                    continue
                if sub not in top:
                    msg = f"{rel}: `spa {sub}` is not a spa subcommand"
                    (pending if f"spa {sub}" in planned else errors).append(msg)
                    continue
                nested = cli.choices(sub) if subsub else None
                if nested and subsub not in nested:
                    errors.append(f"{rel}: `spa {sub} {subsub}` is not a spa subcommand")
        for name in extract_slash_commands(text):
            if name in seen:
                continue
            seen.add(name)
            if not (commands_dir / f"{name}.md").is_file():
                errors.append(f"{rel}: references missing slash command /{name}")
    return errors, pending, notes


# --- main ------------------------------------------------------------------------------


def run(
    repo: Path = REPO, bundle: Path | None = None, bundle_only: bool = False, strict: bool = False
) -> Report:
    bundle = bundle or repo / "plugin"
    report = Report()
    if bundle_only:
        report.errors += check_manifest(bundle)
        return report
    report.errors += check_drift(repo, bundle)
    errors, notes = check_routing_core(repo)
    report.errors += errors
    report.notes += notes
    errors, pending, notes = check_references(repo)
    report.errors += errors
    report.notes += notes
    if strict:
        report.errors += pending
    else:
        report.pending += pending
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bundle", type=Path, help="bundle directory (default plugin/)")
    ap.add_argument(
        "--bundle-only", action="store_true", help="check plugin/ against MANIFEST.json"
    )
    ap.add_argument("--strict", action="store_true", help="pending references fail too")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    args = ap.parse_args(argv)

    report = run(REPO, args.bundle, args.bundle_only, args.strict)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        for line in report.errors:
            print(f"FAIL  {line}")
        for line in report.pending:
            print(f"PEND  {line}")
        for line in report.notes:
            print(f"NOTE  {line}")
        status = "ok" if report.ok else "FAILED"
        print(
            f"plugin parity {status}: {len(report.errors)} failure(s), "
            f"{len(report.pending)} pending reference(s)"
        )
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
