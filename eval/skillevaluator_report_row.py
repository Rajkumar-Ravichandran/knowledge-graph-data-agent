"""Map native SkillEvaluator JSON reports to portable discover rows."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_SEVERITY_ORDER = ("critical", "high", "medium", "low", "info")


def _severity_from_result(result: Mapping[str, Any]) -> str | None:
    summary = result.get("summary")
    if isinstance(summary, dict):
        for level in _SEVERITY_ORDER:
            count = summary.get(f"{level}_count")
            if isinstance(count, int) and count > 0:
                return level
    finding_counts = result.get("finding_counts")
    if isinstance(finding_counts, dict):
        raw = finding_counts.get("raw_by_severity") or finding_counts.get("unique_by_severity")
        if isinstance(raw, dict):
            for level in _SEVERITY_ORDER:
                count = raw.get(level)
                if isinstance(count, int) and count > 0:
                    return level
    return None


def _failure_reason(result: Mapping[str, Any]) -> str:
    legacy = result.get("legacy")
    if isinstance(legacy, dict):
        errors = legacy.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, str) and first.strip():
                return first.strip()[:200]
    summary = result.get("summary")
    if isinstance(summary, dict):
        for key in ("first_error", "headline", "status_message"):
            value = summary.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:200]
    validator = result.get("validator")
    if isinstance(validator, str) and validator.strip():
        return f"{validator.strip()} did not pass tier-1"
    return "SkillEvaluator tier-1 gate did not pass"


def _top_finding_id(report: Mapping[str, Any], severity: str | None) -> str | None:
    groups = report.get("finding_groups")
    if not isinstance(groups, list):
        return None
    preferred = severity or "high"
    order = [preferred, *[s for s in _SEVERITY_ORDER if s != preferred]]
    for level in order:
        for group in groups:
            if not isinstance(group, dict):
                continue
            if group.get("severity") != level:
                continue
            finding_id = group.get("finding_id")
            if isinstance(finding_id, str) and finding_id.strip():
                return finding_id.strip()
    return None


def portable_row_from_native_report(skill_id: str, report: Mapping[str, Any]) -> dict[str, Any]:
    """Build one portable skill_results row from a skillevaluator JSON report."""
    if not isinstance(skill_id, str) or not skill_id.strip():
        raise ValueError("skill_id must be a non-empty string")
    success = bool(report.get("overall_passed"))
    row: dict[str, Any] = {"skill_id": skill_id.strip(), "success": success, "tier": 1}
    if success:
        return row
    blocking_failure: Mapping[str, Any] | None = None
    for result in report.get("results") or []:
        if not isinstance(result, dict) or result.get("passed"):
            continue
        gating = result.get("gating")
        blocking = True
        if isinstance(gating, dict) and gating.get("blocking") is False:
            blocking = False
        if blocking:
            blocking_failure = result
            break
    if blocking_failure is None:
        row["failure_reason"] = report.get("overall_status") or "tier-1 failed"
        return row
    severity = _severity_from_result(blocking_failure)
    if severity in ("critical", "high", "medium", "low"):
        row["severity"] = severity
    finding_id = _top_finding_id(report, severity)
    if finding_id:
        row["finding_id"] = finding_id
    row["failure_reason"] = _failure_reason(blocking_failure)
    return row


def load_native_report(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return raw
