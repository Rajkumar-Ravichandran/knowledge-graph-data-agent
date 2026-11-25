#!/usr/bin/env python3
"""Audit knowledge graph frontmatter for structural defects that break links and loading.

    python scripts/audit_kg_frontmatter.py            # human-readable report
    python scripts/audit_kg_frontmatter.py --json

Finds: missing or unparseable frontmatter, missing `id`/`title`/`type`/`related`, ids that
break the filename rule, `type` that disagrees with the directory, `links:` used instead of
`related:`, `last_updated` instead of `last_verified`, `related` entries written as paths or
wikilinks, and `related` ids that do not exist. Most of these are fixed automatically by
`scripts/fix_kg_frontmatter.py`. Exit 1 if any defect is found.

Unlike `spa kg validate`, this works on files the loader cannot parse, and it does not check
per-type fields or SQL; run both.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from spa.kg.taxonomy import id_ok, is_node_path, type_for_path
from spa.paths import KG_ROOT

FM_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.S)
FIXABLE = {
    "missing-id",
    "links-key",
    "related-not-bare",
    "missing-related",
    "missing-type",
    "missing-title",
    "last-updated",
}


@dataclass
class Defect:
    path: str
    code: str
    message: str

    @property
    def fixable(self) -> bool:
        return self.code in FIXABLE


def iter_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.md") if is_node_path(p.relative_to(root).as_posix()))


def read_frontmatter(path: Path) -> tuple[dict | None, str | None]:
    """(meta, error). meta is None when there is no usable frontmatter."""
    m = FM_RE.match(path.read_text(encoding="utf-8"))
    if not m:
        return None, "no YAML frontmatter block"
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        return None, f"YAML error: {str(e).splitlines()[0]}"
    if not isinstance(meta, dict):
        return None, "frontmatter is not a mapping"
    return meta, None


def is_bare(ref: str) -> bool:
    return not ("/" in ref or ref.endswith(".md") or "[[" in ref or "]]" in ref or "|" in ref)


def audit(root: Path | None = None) -> list[Defect]:
    root = Path(root or KG_ROOT)
    parsed: dict[Path, dict] = {}
    defects: list[Defect] = []
    for path in iter_files(root):
        rel = path.relative_to(root).as_posix()
        meta, err = read_frontmatter(path)
        if err:
            defects.append(Defect(rel, "frontmatter", err))
            continue
        parsed[path] = meta
    known = {str(m.get("id") or p.stem) for p, m in parsed.items()}

    for path, meta in parsed.items():
        rel = path.relative_to(root).as_posix()

        def add(code: str, message: str, rel: str = rel) -> None:
            defects.append(Defect(rel, code, message))

        dir_type = type_for_path(rel)
        if dir_type is None:
            add("untyped-dir", "file is not under a typed directory")
        node_id = meta.get("id")
        if not node_id:
            add("missing-id", "no `id`")
        elif dir_type and not id_ok(dir_type, str(node_id), path.stem):
            add("bad-id", f"id `{node_id}` breaks the id rule for file `{path.name}`")
        if not meta.get("title"):
            add("missing-title", "no `title`")
        if "type" not in meta:
            add("missing-type", "no `type`")
        elif dir_type and meta["type"] != dir_type:
            add("type-mismatch", f"type `{meta['type']}` but directory says `{dir_type}`")
        if "last_updated" in meta and "last_verified" not in meta:
            add("last-updated", "`last_updated` should be `last_verified`")
        if "links" in meta:
            add("links-key", "`links:` is ignored; use `related:`")
        if "related" not in meta:
            if "links" not in meta:
                add("missing-related", "no `related` (use `related: []`)")
            continue
        related = meta["related"]
        if related is None:
            related = []
        if not isinstance(related, list):
            add("related-not-list", "`related` must be a list")
            continue
        for ref in related:
            ref = str(ref[0] if isinstance(ref, list) and ref else ref)
            if not is_bare(ref):
                add("related-not-bare", f"`{ref}` must be a bare node id")
            elif ref not in known:
                add("related-unknown", f"`{ref}` does not exist")
    return defects


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    defects = audit(args.kg_root)
    if args.json:
        print(json.dumps([asdict(d) | {"fixable": d.fixable} for d in defects], indent=1))
    else:
        for d in defects:
            print(f"{d.path}: [{d.code}] {d.message}" + ("  (auto-fixable)" if d.fixable else ""))
        fixable = sum(d.fixable for d in defects)
        print(
            f"{len(defects)} defect(s), {fixable} auto-fixable"
            + ("; run scripts/fix_kg_frontmatter.py" if fixable else "")
        )
    return 1 if defects else 0


if __name__ == "__main__":
    raise SystemExit(main())
