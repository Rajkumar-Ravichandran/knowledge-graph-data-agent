"""End-to-end tier-1 discover stack on sketch rows."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROWS = ROOT / "examples" / "skillevaluator" / "discover-rows-sketch.json"
TRACEBENCH = Path(os.environ.get("TRACEBENCH_ROOT", ROOT.parent / "TraceBench"))
SCRIPT = ROOT / "eval" / "compose_tier1_discover_stack.py"


def test_stack_writes_portable_and_autofa(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--rows",
            str(ROWS),
            "--run-id",
            "stack-sketch",
            "--out-dir",
            str(tmp_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    portable = json.loads((tmp_path / "skillevaluator-portable.json").read_text())
    assert portable["summary"]["failed_skills"] == 1
    autofa = json.loads((tmp_path / "autofa-export.json").read_text())
    assert len(autofa["cards"]) == 1


@pytest.mark.skipif(not (TRACEBENCH / "src" / "tracebench").is_dir(), reason="TraceBench sibling")
def test_stack_tracebench_import() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--rows",
                str(ROWS),
                "--run-id",
                "stack-import",
                "--out-dir",
                "artifacts",
                "--tracebench-import",
            ],
            cwd=tmp_path,
            env={**os.environ, "TRACEBENCH_ROOT": str(TRACEBENCH)},
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr or proc.stdout
        output = tmp_path / "artifacts"
        ski = json.loads((output / "skillevaluator-discover.json").read_text())
        assert ski["gate_status"] == "fail"
        skill_ship = json.loads((output / "ship-receipt-skillevaluator.json").read_text())
        assert skill_ship["decision"] == "hold"
        autofa = json.loads((output / "autofa-discover.json").read_text())
        assert autofa["producer"] == "tracebench.autofa-discover-import"
        autofa_ship = json.loads((output / "ship-receipt-autofa.json").read_text())
        assert autofa_ship["decision"] == "abstain_review"
