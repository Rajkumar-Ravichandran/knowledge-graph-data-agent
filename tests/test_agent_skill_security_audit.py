"""The optional SkillSpector gate fails closed and keeps only exact reviewed findings."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


audit = _load("audit_agent_skills")


def _report(
    *, complete: bool = True, coverage: float = 100.0, issues=None, suppressed_records=None
):
    suppressed_records = [] if suppressed_records is None else suppressed_records
    return {
        "execution_successful": True,
        "analysis_completeness": {
            "is_complete": complete,
            "coverage_percent": coverage,
            "total_components": 1,
            "scanned_components": 1 if complete else 0,
            "ledger_exceptions": [],
        },
        "risk_assessment": {"recommendation": "SAFE"},
        "issues": [] if issues is None else issues,
        "suppressed_count": len(suppressed_records),
        "suppressed": suppressed_records,
    }


def test_checked_in_baseline_has_only_the_two_reviewed_exact_fingerprints():
    audit.validate_baseline(audit.BASELINE_PATH)


def test_baseline_rejects_wildcard_rules(tmp_path):
    baseline = audit.BASELINE_PATH.read_text(encoding="utf-8").replace(
        "rules: []", "rules:\n  - rule_id: EA2"
    )
    path = tmp_path / "baseline.yaml"
    path.write_text(baseline, encoding="utf-8")

    with pytest.raises(audit.AuditError, match="wildcard"):
        audit.validate_baseline(path)


def test_discovery_rejects_a_skill_folder_without_a_manifest(tmp_path):
    skills = tmp_path / "skills"
    (skills / "missing-manifest").mkdir(parents=True)

    with pytest.raises(audit.AuditError, match="no regular SKILL.md"):
        audit.discover_skills(skills)


def test_discovery_rejects_a_skill_collection_with_a_root_manifest(tmp_path):
    skills = tmp_path / "skills"
    skills.mkdir()
    (skills / "SKILL.md").write_text("unexpected root skill\n", encoding="utf-8")

    with pytest.raises(audit.AuditError, match="collection root cannot contain"):
        audit.discover_skills(skills)


def test_discovery_rejects_symlinked_skill_content(tmp_path):
    skills = tmp_path / "skills"
    skill = skills / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: demo\n---\n", encoding="utf-8")
    (skill / "linked.md").symlink_to(skill / "SKILL.md")

    with pytest.raises(audit.AuditError, match="cannot contain symlinks"):
        audit.discover_skills(skills)


def test_report_requires_complete_coverage():
    with pytest.raises(audit.AuditError, match="incomplete scan"):
        audit.validate_report(_report(complete=False, coverage=80.0), "demo")


def test_report_rejects_active_findings():
    finding = {"id": "E2", "location": {"file": "SKILL.md", "start_line": 9}}
    with pytest.raises(audit.AuditError, match="active finding E2 at SKILL.md:9"):
        audit.validate_report(_report(issues=[finding]), "demo")


def test_report_requires_the_expected_exact_suppressions():
    with pytest.raises(audit.AuditError, match="expected 1 reviewed suppression"):
        audit.validate_report(_report(), "judge")

    judge = audit.EXPECTED_SUPPRESSED_FINDINGS["judge"]
    assert audit.validate_report(_report(suppressed_records=list(judge)), "judge") == (1, 0)
    assert audit.validate_report(_report(), "account-health") == (0, 0)


def test_report_rejects_a_same_count_suppression_with_changed_identity():
    finding = dict(audit.EXPECTED_SUPPRESSED_FINDINGS["judge"][0])
    finding["finding"] = "different finding"

    with pytest.raises(audit.AuditError, match="differ from the reviewed exact set"):
        audit.validate_report(_report(suppressed_records=[finding]), "judge")


def test_report_rejects_boolean_suppression_count():
    report = _report(suppressed_records=list(audit.EXPECTED_SUPPRESSED_FINDINGS["judge"]))
    report["suppressed_count"] = True

    with pytest.raises(audit.AuditError, match="expected 1 reviewed suppression"):
        audit.validate_report(report, "judge")


def test_report_keeps_nonfatal_inspection_caveats_visible():
    report = _report()
    report["analysis_completeness"]["ledger_exceptions"] = [
        {"fatal": False, "reason_code": "reference_missing"}
    ]

    assert audit.validate_report(report, "demo") == (0, 1)


def test_command_disables_llm_and_fails_on_incomplete_or_new_findings(tmp_path):
    command = audit.build_scan_command(
        "/usr/bin/uvx",
        tmp_path / "demo",
        audit.BASELINE_PATH,
        tmp_path / "report.json",
    )

    assert "skillspector==2.14.0" in command
    assert "--no-llm" in command
    assert "--fail-on-incomplete" in command
    assert "--fail-on-findings" in command
    assert command[command.index("--baseline") + 1] == str(audit.BASELINE_PATH)


def test_audit_times_out_a_stalled_scanner(monkeypatch):
    monkeypatch.setattr(audit.shutil, "which", lambda _: "/usr/bin/uvx")

    def stalled(*args, **kwargs):
        raise audit.subprocess.TimeoutExpired("skillspector", 120)

    with pytest.raises(audit.AuditError, match="exceeded the 120-second limit"):
        audit.run_audit(runner=stalled)


def test_audit_scans_every_skill_with_a_fail_closed_command(monkeypatch):
    calls = []

    def fake_which(name):
        assert name == "uvx"
        return "/usr/bin/uvx"

    def fake_run(command, *, capture_output, text, check, timeout):
        assert capture_output and text and not check and timeout == 120
        calls.append(command)
        skill_name = Path(command[command.index("scan") + 1]).name
        report_path = Path(command[command.index("--output") + 1])
        report_path.write_text(
            json.dumps(
                _report(
                    suppressed_records=list(
                        audit.EXPECTED_SUPPRESSED_FINDINGS.get(skill_name, ())
                    )
                )
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(audit.shutil, "which", fake_which)
    summary = audit.run_audit(runner=fake_run)

    assert summary.skill_count == len(audit.discover_skills(REPO / "skills"))
    assert summary.suppressed_count == 2
    assert summary.caveat_count == 0
    assert len(calls) == summary.skill_count
    assert all("--fail-on-incomplete" in command for command in calls)
