"""CLI smoke for eval/export_tracebench_context.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "eval" / "export_tracebench_context.py"
INPUT = ROOT / "examples" / "tracebench" / "fcr-query-result.txt"
NEED_GRAPH = ROOT / "examples" / "tracebench" / "fcr-need-graph.json"


def test_export_script_writes_need_graph_benchmark(tmp_path: Path) -> None:
    out = tmp_path / "benchmark.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--benchmark-id",
            "kga-sql-context-ci",
            "--case-id",
            "fcr-vendor-sample",
            "--input",
            str(INPUT),
            "--evidence",
            "fcr_rate",
            "--evidence",
            "channel: chat",
            "--evidence",
            "PartnerB",
            "--need-graph",
            str(NEED_GRAPH),
            "--out",
            str(out),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    bench = json.loads(out.read_text(encoding="utf-8"))
    case = bench["cases"][0]
    assert case["evidence_need_graph"]["nodes"]
    assert "PartnerB" in "\n".join(case["strategies"]["log-dedupe"]["calls"])
