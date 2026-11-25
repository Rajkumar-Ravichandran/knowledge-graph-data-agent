#!/usr/bin/env python3
"""Optional pre-publish check: no tracked public file is byte-identical to a file in a
reference tree. Set SPA_INTERNAL_REF to the private repo path (never commit that path)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "__pycache__", "plugin/.venv", ".pytest_cache", ".ruff_cache"}
SKIP_SUFFIXES = {".duckdb", ".pyc", ".npz"}
MIN_BYTES = 64  # ignore empty boilerplate (.gitkeep, empty __init__.py, …)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tracked_files(root: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    return [root / p.decode() for p in proc.stdout.split(b"\0") if p]


def index_internal(ref: Path) -> dict[str, list[Path]]:
    out: dict[str, list[Path]] = {}
    for dirpath, dirnames, filenames in os.walk(ref):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and d != ".claude"]
        for name in filenames:
            if name == ".gitkeep" or any(name.endswith(s) for s in SKIP_SUFFIXES):
                continue
            path = Path(dirpath) / name
            try:
                if path.stat().st_size < MIN_BYTES:
                    continue
                digest = sha256(path)
            except OSError:
                continue
            out.setdefault(digest, []).append(path)
    return out


def main() -> int:
    ref_raw = os.environ.get("SPA_INTERNAL_REF", "").strip()
    if not ref_raw:
        print(
            "skip: set SPA_INTERNAL_REF to the private repo path to run verbatim comparison",
            file=sys.stderr,
        )
        return 0
    ref = Path(ref_raw).expanduser().resolve()
    if not ref.is_dir():
        print(f"error: SPA_INTERNAL_REF is not a directory: {ref}", file=sys.stderr)
        return 2
    internal = index_internal(ref)
    hits: list[str] = []
    for path in tracked_files(REPO):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.name == ".gitkeep" or any(path.name.endswith(s) for s in SKIP_SUFFIXES):
            continue
        try:
            if path.stat().st_size < MIN_BYTES:
                continue
            digest = sha256(path)
        except OSError:
            continue
        others = internal.get(digest, [])
        for other in others:
            if other.resolve() == path.resolve():
                continue
            hits.append(f"{path.relative_to(REPO)} == {other}")

    if hits:
        print("verbatim hash matches with SPA_INTERNAL_REF:", file=sys.stderr)
        for line in hits[:50]:
            print(f"  {line}", file=sys.stderr)
        if len(hits) > 50:
            print(f"  ... and {len(hits) - 50} more", file=sys.stderr)
        return 1
    print(f"ok: no byte-identical files among {len(tracked_files(REPO))} tracked paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
