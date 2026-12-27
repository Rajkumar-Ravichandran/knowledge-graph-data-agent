"""TRACE_BENCH_DISCOVER.md tracks TraceBench portable importer count."""

from __future__ import annotations

from pathlib import Path

# TraceBench tests/test_portfolio_discover_smoke.EXPECTED_DISCOVER_IMPORTERS
EXPECTED_PORTABLE_DISCOVER_IMPORTERS = 173

DOC = Path(__file__).resolve().parents[1] / "docs" / "integrations" / "TRACE_BENCH_DISCOVER.md"


def test_trace_bench_discover_doc_importer_count_and_trends() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert f"**{EXPECTED_PORTABLE_DISCOVER_IMPORTERS}**" in text
    assert "19 offline" not in text
    assert "resolvelab-discover-import" in text
    assert "tracely-discover-import" in text
    assert "tracerecheck-discover-import" in text
    assert "aec-discover-import" in text
    assert "AEC_DISCOVER_COMPOSE" in text
    assert "teb-discover-import" in text
    assert "TEB_DISCOVER_COMPOSE" in text
    assert "waza-discover-import" in text
    assert "WAZA_DISCOVER_COMPOSE" in text
    assert "evalview-discover-import" in text
    assert "EVALVIEW_DISCOVER_COMPOSE" in text
    assert "AUTOFA_DISCOVER_COMPOSE" in text
    assert "DISCOVER_COMPOSE_CATALOG" in text
    assert "assert-eval-discover-import" in text
    assert "waku-gate-discover-import" in text
    assert "hindsight-session-discover-import" in text
    assert "safelabs-eval-discover-import" in text
    assert "skillsbench-discover-import" in text
    assert "agentenv-discover-import" in text
    assert "clawbench-discover-import" in text
    assert "pandaprobe-discover-import" in text
    assert "traceroot-discover-import" in text
    assert "agentstrace-discover-import" in text
    assert "agentrail-discover-import" in text
    assert "noca-discover-import" in text
    assert "harness2-discover-import" in text
    assert "shannon-discover-import" in text
    assert "websitebench-discover-import" in text
    assert "ifixai-discover-import" in text
