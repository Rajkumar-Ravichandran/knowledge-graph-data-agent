"""CLI smoke for eval/build_browsecomp_discover_summary.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "eval" / "build_browsecomp_discover_summary.py"
ROWS = ROOT / "examples" / "browsecomp" / "query-results-sketch.json"


def test_build_browsecomp_portable_summary(tmp_path: Path) -> None:
    out = tmp_path / "portable.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--run-id",
            "kga-browsecomp-sketch",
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
    assert payload["schema_version"] == 1
    assert payload["retriever_label"] == "bm25/tevatron-sketch"
    assert payload["summary"]["failed_tasks"] == 1


def _run(
    rows: Path, out: Path, *, run_id: str = "run-1", benchmark: str = "BrowseComp-Plus"
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--run-id",
            run_id,
            "--rows",
            str(rows),
            "--out",
            str(out),
            "--benchmark-name",
            benchmark,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _write_rows(tmp_path: Path, update: dict[str, object]) -> Path:
    payload = json.loads(ROWS.read_text(encoding="utf-8"))
    payload.update(update)
    source = tmp_path / "rows.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    return source


def test_rejects_duplicate_query_ids(tmp_path: Path) -> None:
    payload = json.loads(ROWS.read_text(encoding="utf-8"))
    payload["query_results"].append(dict(payload["query_results"][0]))
    source = tmp_path / "duplicates.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    result = _run(source, tmp_path / "out.json")

    assert result.returncode == 1
    assert "duplicate query_id" in result.stderr


def test_rejects_duplicate_explicit_task_ids(tmp_path: Path) -> None:
    payload = json.loads(ROWS.read_text(encoding="utf-8"))
    payload["query_results"][0]["task_id"] = "same-task"
    payload["query_results"][1]["task_id"] = "same-task"
    source = tmp_path / "duplicates.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    result = _run(source, tmp_path / "out.json")

    assert result.returncode == 1
    assert "duplicate task_id" in result.stderr


def test_rejects_blank_run_id_and_benchmark_name(tmp_path: Path) -> None:
    result_run = _run(ROWS, tmp_path / "run.json", run_id="  ")
    result_benchmark = _run(ROWS, tmp_path / "benchmark.json", benchmark="  ")

    assert result_run.returncode == 1
    assert "run_id must be a non-empty string" in result_run.stderr
    assert result_benchmark.returncode == 1
    assert "benchmark_name must be a non-empty string" in result_benchmark.stderr


def test_refuses_to_overwrite_input_rows(tmp_path: Path) -> None:
    source = _write_rows(tmp_path, {})

    result = _run(source, source)

    assert result.returncode == 1
    assert "must not overwrite the input" in result.stderr
    assert json.loads(source.read_text(encoding="utf-8"))["query_results"]
