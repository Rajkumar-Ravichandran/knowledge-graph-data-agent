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

EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from subprocess_env import isolated_python_env  # noqa: E402


def _summary_via_import(db: Path, *, portfolio: bool) -> dict[str, Any]:
    from acg.discover_export import summary_from_portfolio_db, summary_from_sketch_db

    if portfolio:
        return summary_from_portfolio_db(db)
    return summary_from_sketch_db(db)


def _summary_via_acg_repo(db: Path, acg_repo: Path, *, portfolio: bool) -> dict[str, Any]:
    script = acg_repo / "eval" / "build_portfolio_discover_summary.py"
    if not script.is_file():
        raise FileNotFoundError(f"missing {script}")
    src = acg_repo / "src"
    cmd = [sys.executable, str(script), "--db", str(db)]
    if portfolio:
        cmd.append("--portfolio")
    proc = subprocess.run(
        cmd,
        cwd=acg_repo,
        env=isolated_python_env(src),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def build_summary(*, db: Path, portfolio: bool = False) -> dict[str, Any]:
    try:
        return _summary_via_import(db, portfolio=portfolio)
    except ImportError:
        acg_repo = os.environ.get("ACG_REPO")
        if not acg_repo:
            raise SystemExit(
                "Install agent-context-graph (pip install -e …) or set ACG_REPO to a checkout."
            ) from None
        return _summary_via_acg_repo(db, Path(acg_repo), portfolio=portfolio)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--db", type=Path, default=None, help="optional sqlite path (sketch ingested)"
    )
    parser.add_argument("--run-id", default="kga-acg-sketch-v1")
    parser.add_argument(
        "--portfolio",
        action="store_true",
        help="multi-fixture discover summary (requires newer ACG)",
    )
    args = parser.parse_args()
    if args.out.exists() and args.db and args.out.resolve() == args.db.resolve():
        raise SystemExit("--out must not overwrite --db")
    db = args.db or Path(tempfile.mkdtemp()) / "acg-sketch.db"
    summary = build_summary(db=db, portfolio=args.portfolio)
    if args.run_id.strip():
        summary = {**summary, "run_id": args.run_id.strip()}
    args.out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
