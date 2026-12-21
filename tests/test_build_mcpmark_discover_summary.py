"""CLI smoke for eval/build_mcpmark_discover_summary.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "eval" / "build_mcpmark_discover_summary.py"
ROWS = ROOT / "examples" / "mcpmark" / "task-results-sketch.json"


def test_build_mcpmark_portable_summary(tmp_path: Path) -> None:
    out = tmp_path / "portable.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--run-id",
            "kga-mcpmark-sketch",
            "--rows",
            str(ROWS),
            "--out",
            str(out),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["mcpmark_verified"] is True
    assert payload["summary"]["failed_tasks"] == 1
    assert payload["task_results"][0]["category_id"] == "postgres"
