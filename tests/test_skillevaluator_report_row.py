"""Portable row extraction from native SkillEvaluator JSON."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.skillevaluator_report_row import portable_row_from_native_report

ROOT = Path(__file__).resolve().parents[1]
PASS_REPORT = ROOT / "reports" / "skillevaluator-output-20261223055740275927-23c56e263186.json"
FAIL_SNIPPET = (
    Path(__file__).parent / "fixtures" / "skillevaluator" / "kg-resolver-fail-snippet.json"
)


@pytest.mark.skipif(not PASS_REPORT.is_file(), reason="run skillevaluator on sql locally first")
def test_pass_report_maps_to_success_row() -> None:
    report = json.loads(PASS_REPORT.read_text(encoding="utf-8"))
    row = portable_row_from_native_report("sql", report)
    assert row["success"] is True
    assert row["tier"] == 1
    assert "failure_reason" not in row


def test_fail_snippet_maps_severity_and_finding() -> None:
    report = json.loads(FAIL_SNIPPET.read_text(encoding="utf-8"))
    row = portable_row_from_native_report("kg-resolver", report)
    assert row["success"] is False
    assert row["severity"] == "high"
    assert row["finding_id"] == "harness.description_budget"
    assert "byte budget" in row["failure_reason"]
