#!/usr/bin/env python3
"""Build TraceBench schema_version 1 portable discover summary from ACG sketch graph."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def _summary_via_import(db: Path) -> dict[str, Any]:
    from acg.discover_export import summary_from_sketch_db

    return summary_from_sketch_db(db)


def _summary_via_acg_repo(db: Path, acg_repo: Path) -> dict[str, Any]:
    script = acg_repo / "eval" / "build_portfolio_discover_summary.py"
    if not script.is_file():
        raise FileNotFoundError(f"missing {script}")
    env = os.environ.copy()
    src = acg_repo / "src"
    env["PYTHONPATH"] = str(src) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(
        [sys.executable, str(script), "--db", str(db)],
        cwd=acg_repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def build_summary(*, db: Path) -> dict[str, Any]:
    try:
        return _summary_via_import(db)
    except ImportError:
        acg_repo = os.environ.get("ACG_REPO")
        if not acg_repo:
            raise SystemExit(
                "Install agent-context-graph (pip install -e …) or set ACG_REPO to a checkout."
            )
        return _summary_via_acg_repo(db, Path(acg_repo))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--db", type=Path, default=None, help="optional sqlite path (sketch ingested)")
    parser.add_argument("--run-id", default="kga-acg-sketch-v1")
    args = parser.parse_args()
    if args.out.exists() and args.db and args.out.resolve() == args.db.resolve():
        raise SystemExit("--out must not overwrite --db")
    db = args.db or Path(tempfile.mkdtemp()) / "acg-sketch.db"
    summary = build_summary(db=db)
    if args.run_id.strip():
        summary = {**summary, "run_id": args.run_id.strip()}
    args.out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())