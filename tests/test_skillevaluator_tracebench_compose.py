"""Discover compose: rows → portable → TraceBench import."""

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


def test_compose_cli_sketch_rows() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        portable = tmp_path / "portable.json"
        discover = tmp_path / "discover.json"
        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT / "eval" / "compose_skillevaluator_discover.py"),
                "--rows",
                str(ROWS),
                "--run-id",
                "kga-ci-sketch",
                "--portable-out",
                str(portable),
                "--tracebench-discover-out",
                str(discover),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 and "TraceBench sibling missing" in (proc.stderr or ""):
            pytest.skip("TraceBench not checked out")
        assert proc.returncode == 0, proc.stderr or proc.stdout
        payload = json.loads(discover.read_text(encoding="utf-8"))
        assert payload["producer"] == "tracebench.skillevaluator-discover-import"
        assert payload["gate_status"] == "fail"
        ship = json.loads((tmp_path / "ship-receipt.json").read_text())
        assert ship["decision"] == "hold"


def test_compose_fails_when_requested_tracebench_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "missing-tracebench"
    monkeypatch.setenv("TRACEBENCH_ROOT", str(missing))
    portable = tmp_path / "portable.json"
    discover = tmp_path / "discover.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "eval" / "compose_skillevaluator_discover.py"),
            "--rows",
            str(ROWS),
            "--run-id",
            "kga-missing-tracebench",
            "--portable-out",
            str(portable),
            "--tracebench-discover-out",
            str(discover),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    assert proc.returncode == 2
    assert "TraceBench sibling missing" in proc.stderr
    assert portable.is_file()
    assert not discover.exists()


@pytest.mark.skipif(not (TRACEBENCH / "src" / "tracebench").is_dir(), reason="TraceBench sibling")
def test_compose_resolves_relative_outputs_before_changing_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRACEBENCH_ROOT", str(TRACEBENCH))
    output = tmp_path / "artifacts"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "eval" / "compose_skillevaluator_discover.py"),
            "--rows",
            str(ROWS),
            "--run-id",
            "kga-relative-output",
            "--portable-out",
            "artifacts/portable.json",
            "--tracebench-discover-out",
            "artifacts/discover.json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert (output / "portable.json").is_file()
    assert (output / "discover.json").is_file()
    assert (output / "ship-receipt.json").is_file()


@pytest.mark.skipif(not (TRACEBENCH / "src" / "tracebench").is_dir(), reason="TraceBench sibling")
def test_matrix_dry_run_then_compose_passes() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        rows = tmp_path / "rows.json"
        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT / "eval" / "run_skillevaluator_tier1_matrix.py"),
                "--dry-run",
                "--check-catalog",
                "--out",
                str(rows),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr
        portable = tmp_path / "portable.json"
        discover = tmp_path / "discover.json"
        proc2 = subprocess.run(
            [
                sys.executable,
                str(ROOT / "eval" / "compose_skillevaluator_discover.py"),
                "--rows",
                str(rows),
                "--run-id",
                "kga-tier1-dry",
                "--portable-out",
                str(portable),
                "--tracebench-discover-out",
                str(discover),
                "--require-pass",
            ],
            cwd=ROOT,
            env={**os.environ, "TRACEBENCH_ROOT": str(TRACEBENCH)},
            capture_output=True,
            text=True,
        )
        assert proc2.returncode == 0, proc2.stderr or proc2.stdout
        audit = json.loads(discover.read_text(encoding="utf-8"))
        assert audit["gate_status"] == "pass"
        ship = json.loads((tmp_path / "ship-receipt.json").read_text())
        assert ship["decision"] == "ship"
        assert ship["passed"] is True
