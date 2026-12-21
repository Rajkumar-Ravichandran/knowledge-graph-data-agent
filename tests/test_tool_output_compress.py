"""Tests for deterministic tool-output compression."""

import pytest

from spa.util.tool_output_compress import (
    compress_tool_output,
    dedupe_consecutive_lines,
    evidence_recall,
    normalize_tool_output,
)


def test_dedupe_consecutive_lines() -> None:
    assert dedupe_consecutive_lines("a\na\nb\n") == "a\nb"


def test_normalize_collapses_semicolon_repeats() -> None:
    assert "x; y" in normalize_tool_output("x; x; x; y")


def test_compress_keeps_required_metric_phrases() -> None:
    raw = (
        "DEBUG batch=1 retry=0\n"
        "fcr_rate: 0.42 for vendor PartnerB\n"
        "DEBUG batch=1 retry=0\n"
        "channel: chat\n"
    )
    required = ["fcr_rate", "channel: chat"]
    out = compress_tool_output(raw, required)
    assert evidence_recall(out, required) == 1.0
    assert "fcr_rate" in out and "channel: chat" in out


def test_evidence_recall_empty_required() -> None:
    assert evidence_recall("anything", []) == 1.0


@pytest.mark.parametrize("required", [[""], ["  "], ["A", "A"]])
def test_rejects_empty_or_duplicate_evidence_markers(required: list[str]) -> None:
    with pytest.raises(ValueError, match="required_evidence"):
        evidence_recall("A", required)


def test_rejects_invalid_context_limits() -> None:
    with pytest.raises(ValueError, match="max_other_lines"):
        compress_tool_output("A", ["A"], max_other_lines=-1)
    with pytest.raises(ValueError, match="max_other_lines"):
        compress_tool_output("A", ["A"], max_other_lines=True)


def test_evidence_lines_survive_single_call_limit() -> None:
    from spa.util.tool_output_compress import compress_tool_output_calls

    calls = compress_tool_output_calls("A\nextra context", ["A"], max_calls=1)
    assert evidence_recall("\n".join(calls), ["A"]) == 1.0
