#!/usr/bin/env python3
"""Fix the mechanical frontmatter defects that audit_kg_frontmatter.py reports.

    python scripts/fix_kg_frontmatter.py            # dry run: show what would change
    python scripts/fix_kg_frontmatter.py --apply    # write the fixes

Fixes, in order: add a missing `id` (from the filename, minus any date prefix for findings
and incidents), add a missing `type` (from the directory), add a missing `title` (from the
first `# ` heading), rename `links:` to `related:`, rename `last_updated:` to
`last_verified:`, rewrite `related` entries written as paths or wikilinks to bare ids, and add
`related: []` when absent.

Edits are line-based inside the frontmatter, so comments, key order and quoting elsewhere are
untouched. Idempotent: a second run changes nothing.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path, PurePosixPath

import yaml

from spa.kg.taxonomy import is_node_path, type_for_path
from spa.paths import KG_ROOT

FM_RE = re.compile(r"\A(---\s*\n)(.*?)(\n---\s*(?:\n|\Z))", re.S)
DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}-")
KEY_RE = re.compile(r"^([A-Za-z_][\w-]*)\s*:(.*)$")


def normalize_ref(ref: str) -> str:
    """`[[core/metrics/fcr_rate.md|FCR]]` -> `fcr_rate`."""
    ref = str(ref).strip().strip("'\"")
    ref = ref.removeprefix("[[").removesuffix("]]")
    ref = ref.split("|", 1)[0].strip()
    ref = PurePosixPath(ref).name if "/" in ref else ref
    return ref.removesuffix(".md")


def _flatten(value) -> list[str]:
    if isinstance(value, list):
        return [x for v in value for x in _flatten(v)]
    return [] if value is None else [str(value)]


def derive_id(path: Path, node_type: str | None) -> str:
    stem = path.stem
    if node_type in {"finding", "data-incident"}:
        stem = DATE_PREFIX.sub("", stem)
    return stem


def _top_keys(lines: list[str]) -> dict[str, int]:
    return {m.group(1): i for i, line in enumerate(lines) if (m := KEY_RE.match(line))}


def _block_end(lines: list[str], start: int) -> int:
    """Index after the last indented/list line belonging to the key at `start`."""
    end = start + 1
    while end < len(lines) and (lines[end].startswith((" ", "\t", "-")) or not lines[end].strip()):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return end


def _fix_related(lines: list[str], changes: list[str]) -> list[str]:
    keys = _top_keys(lines)
    if "related" not in keys:
        return lines
    i = keys["related"]
    end = _block_end(lines, i)
    inline = KEY_RE.match(lines[i]).group(2).strip()
    raw = inline or "\n".join(lines[i + 1 : end])
    try:
        refs = _flatten(yaml.safe_load(raw)) if raw.strip() else []
    except yaml.YAMLError:
        refs = [r.strip().lstrip("-").strip() for r in re.split(r"[,\n]", raw.strip().strip("[]"))]
        refs = [r for r in refs if r]
    fixed = list(dict.fromkeys(n for r in refs if (n := normalize_ref(r))))
    if fixed == refs:
        return lines
    changes.append(f"related normalised: {refs} -> {fixed}")
    return lines[:i] + [f"related: [{', '.join(fixed)}]"] + lines[end:]


def fix_text(text: str, path: Path, kg_root: Path) -> tuple[str, list[str]]:
    m = FM_RE.match(text)
    if not m:
        return text, []
    rel = path.relative_to(kg_root).as_posix()
    node_type = type_for_path(rel)
    lines = m.group(2).split("\n")
    changes: list[str] = []
    keys = _top_keys(lines)

    if "links" in keys and "related" not in keys:
        lines[keys["links"]] = "related:" + KEY_RE.match(lines[keys["links"]]).group(2)
        changes.append("renamed links -> related")
    if "last_updated" in keys and "last_verified" not in keys:
        lines[keys["last_updated"]] = "last_verified:" + KEY_RE.match(
            lines[keys["last_updated"]]
        ).group(2)
        changes.append("renamed last_updated -> last_verified")
    lines = _fix_related(lines, changes)
    keys = _top_keys(lines)

    prepend = []
    if "id" not in keys:
        prepend.append(f"id: {derive_id(path, node_type)}")
        changes.append(f"added id {derive_id(path, node_type)}")
    if "title" not in keys:
        heading = re.search(r"^#\s+(.+?)\s*$", text[m.end() :], re.M)
        title = heading.group(1) if heading else derive_id(path, node_type).replace("_", " ")
        prepend.append(f"title: {yaml.safe_dump(title, width=10**6).splitlines()[0]}")
        changes.append("added title")
    if "type" not in keys and node_type:
        prepend.append(f"type: {node_type}")
        changes.append(f"added type {node_type}")
    if "related" not in keys:
        lines.append("related: []")
        changes.append("added related: []")
    if not changes:
        return text, []
    new_fm = "\n".join(prepend + lines)
    return m.group(1) + new_fm + m.group(3) + text[m.end() :], changes


def fix_all(kg_root: Path | None = None, apply: bool = False) -> dict[str, list[str]]:
    kg_root = Path(kg_root or KG_ROOT)
    out: dict[str, list[str]] = {}
    for path in sorted(kg_root.rglob("*.md")):
        rel = path.relative_to(kg_root).as_posix()
        if not is_node_path(rel):
            continue
        text = path.read_text(encoding="utf-8")
        new, changes = fix_text(text, path, kg_root)
        if changes:
            out[rel] = changes
            if apply:
                path.write_text(new, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--apply", action="store_true", help="write fixes (default: dry run)")
    args = ap.parse_args(argv)
    results = fix_all(args.kg_root, args.apply)
    for rel, changes in results.items():
        for c in changes:
            print(f"{rel}: {c}")
    verb = "fixed" if args.apply else "would fix"
    print(
        f"{verb} {len(results)} file(s)"
        + ("" if args.apply or not results else "; re-run with --apply")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
