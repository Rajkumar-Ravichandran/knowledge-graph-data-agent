"""CLI smoke for eval/build_acg_discover_summary.py."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "eval" / "build_acg_discover_summary.py"
ACG_ROOT = ROOT.parent / "agent-context-graph"


def _load_summary_builder():
    spec = importlib.util.spec_from_file_location("build_acg_discover_summary", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_acg_dependency_has_actionable_error_without_import_context(monkeypatch) -> None:
    builder = _load_summary_builder()

    def missing_dependency(*_args, **_kwargs):
        raise ImportError("optional package detail")

    monkeypatch.setattr(builder, "_summary_via_import", missing_dependency)
    monkeypatch.delenv("ACG_REPO", raising=False)

    with pytest.raises(SystemExit, match="Install agent-context-graph") as error:
        builder.build_summary(db=Path("unused.db"))

    assert error.value.__suppress_context__ is True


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
    assert payload["summary"]["total_tasks"] >= 21
    assert payload["summary"]["failed_tasks"] == 0
