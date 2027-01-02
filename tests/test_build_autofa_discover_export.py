"""AutoFA card export from SkillEvaluator discover rows."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from eval.build_autofa_discover_export import build_autofa_export

ROOT = Path(__file__).resolve().parents[1]
ROWS = ROOT / "examples" / "skillevaluator" / "discover-rows-sketch.json"
SCRIPT = ROOT / "eval" / "build_autofa_discover_export.py"
TRACEBENCH = Path(os.environ.get("TRACEBENCH_ROOT", ROOT.parent / "TraceBench"))


def test_build_cards_from_sketch_failures() -> None:
    doc = json.loads(ROWS.read_text(encoding="utf-8"))
    export = build_autofa_export(doc, export_id="kga-sketch-test")
    assert export["schema_version"] == 1
    assert len(export["cards"]) == 1
    card = export["cards"][0]
    assert card["id"] == "kg-resolver"
    assert card["pattern"] == "harness_description_budget"
    assert card["excerpts"][0]["redacted_text"] == (
        "skill=kg-resolver; tier=1; source=kga.skillevaluator.tier1; Skill gate did not pass"
    )


def test_failure_reason_is_not_exported() -> None:
    doc = json.loads(ROWS.read_text(encoding="utf-8"))
    doc["skill_results"][1]["failure_reason"] = "private marker CUSTOMER-SECRET-DO-NOT-EXPORT"

    export = build_autofa_export(doc, export_id="kga-private-reason-test")

    assert "CUSTOMER-SECRET-DO-NOT-EXPORT" not in json.dumps(export)
    assert export["cards"][0]["excerpts"][0]["redacted_text"].endswith(
        "Skill gate did not pass"
    )


def test_all_pass_raises() -> None:
    doc = json.loads(ROWS.read_text(encoding="utf-8"))
    doc["skill_results"] = [row for row in doc["skill_results"] if row["success"]]
    with pytest.raises(ValueError, match="at least one failed"):
        build_autofa_export(doc, export_id="empty")


@pytest.mark.skipif(not (TRACEBENCH / "src" / "tracebench").is_dir(), reason="TraceBench sibling")
def test_cli_round_trip_to_tracebench_import(tmp_path: Path) -> None:
    export_path = tmp_path / "autofa.json"
    discover_path = tmp_path / "artifacts" / "discover.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--rows",
            str(ROWS),
            "--export-id",
            "kga-cli-sketch",
            "--out",
            str(export_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    proc2 = subprocess.run(
        [
            sys.executable,
            str(ROOT / "eval" / "compose_autofa_discover.py"),
            "--export",
            str(export_path),
            "--discover-out",
            "artifacts/discover.json",
        ],
        cwd=tmp_path,
        env={**os.environ, "TRACEBENCH_ROOT": str(TRACEBENCH)},
        capture_output=True,
        text=True,
    )
    assert proc2.returncode == 0, proc2.stderr or proc2.stdout
    audit = json.loads(discover_path.read_text(encoding="utf-8"))
    assert audit["producer"] == "tracebench.autofa-discover-import"
    assert len(audit["findings"]) == 1
    ship = json.loads((discover_path.parent / "ship-receipt.json").read_text())
    assert ship["decision"] == "abstain_review"
