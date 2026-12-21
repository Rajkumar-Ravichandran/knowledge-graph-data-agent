"""Tests for TraceBench context benchmark export."""

from spa.util.tracebench_context import build_context_case, wrap_benchmark


def test_build_context_case_preserves_evidence() -> None:
    raw = "noise\nmetric fcr_rate = 0.42\nnoise\nchannel: chat\n"
    case = build_context_case(
        "kga-sql-1",
        raw,
        ["fcr_rate", "channel: chat"],
    )
    assert case["strategies"]["log-dedupe"]["calls"]
    joined = "\n".join(case["strategies"]["log-dedupe"]["calls"])
    assert "fcr_rate" in joined and "channel: chat" in joined


def test_wrap_benchmark_schema() -> None:
    case = build_context_case("a", "full line", ["full"])
    bench = wrap_benchmark("kga-export-v1", [case])
    assert bench["schema_version"] == 1
    assert bench["id"] == "kga-export-v1"
    assert len(bench["cases"]) == 1