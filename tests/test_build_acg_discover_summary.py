"""CLI smoke for eval/build_acg_discover_summary.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "eval" / "build_acg_discover_summary.py"
ACG_ROOT = ROOT.parent / "agent-context-graph"


def test_build_acg_portable_summary_with_acg_repo(tmp_path: Path) -> None:
    if not ACG_ROOT.is_dir():
        return
    out = tmp_path / "portable.json"
    env = os.environ.copy()
    env["ACG_REPO"] = str(ACG_ROOT)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), "--run-id", "kga-acg-ci-sketch"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["graph_label"] == "agent-context-graph"
    assert payload["run_id"] == "kga-acg-ci-sketch"
    assert payload["summary"]["failed_tasks"] == 0


def test_build_acg_portfolio_summary_with_acg_repo(tmp_path: Path) -> None:
    if not ACG_ROOT.is_dir():
        return
    out = tmp_path / "portfolio.json"
    env = os.environ.copy()
    env["ACG_REPO"] = str(ACG_ROOT)
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--out",
            str(out),
            "--portfolio",
            "--run-id",
            "kga-acg-portfolio",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["summary"]["total_tasks"] >= 12
    assert payload["summary"]["failed_tasks"] == 0