"""CLI smoke for eval/build_skillevaluator_discover_summary.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "eval" / "build_skillevaluator_discover_summary.py"


def test_build_portable_summary(tmp_path: Path) -> None:
    out = tmp_path / "portable.json"
    rows = tmp_path / "rows.json"
    rows.write_text(
        json.dumps(
            {
                "evaluator_version": "1.5.0",
                "skill_results": [
                    {
                        "skill_id": "sql",
                        "success": False,
                        "tier": 1,
                        "finding_id": "harness.description_budget",
                        "failure_reason": "private marker CUSTOMER-SECRET-DO-NOT-EXPORT",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--run-id",
            "kga-ci-sketch",
            "--rows",
            str(rows),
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
    assert payload["schema_version"] == 1
    assert payload["summary"]["failed_skills"] == 1
    assert len(payload["skill_results"]) == 1
    assert payload["skill_results"][0]["finding_id"] == "harness.description_budget"
    assert "failure_reason" not in json.dumps(payload)
    assert "CUSTOMER-SECRET-DO-NOT-EXPORT" not in json.dumps(payload)
