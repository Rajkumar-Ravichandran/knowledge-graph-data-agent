"""Run a pinned, static security scan over each source skill with exact baselines."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCANNER_VERSION = "2.14.0"
BASELINE_PATH = ROOT / "security" / f"skillspector-baseline-{SCANNER_VERSION}.yaml"
EXPECTED_BASELINE = {
    (
        "sha256:e38d10e9719a8e93b89484e78968563526d918f5170aac76c99112a70a4f0657",
        "EA2",
        "SKILL.md",
    ),
    (
        "sha256:7639c20d8f2d77f3575a51833b346b46b9459a68d626d6d602703558f974d800",
        "EA2",
        "SKILL.md",
    ),
}
EXPECTED_SUPPRESSED_FINDINGS = {
    "judge": (
        {
            "id": "EA2",
            "finding": "without asking",
            "location": {"file": "SKILL.md", "start_line": 48, "start_column": 52},
            "match_fingerprint": "8dc77d3dce9ba1f2672e813265a1b1a0c8594866ef38a4e978bf4f4451795465",
            "suppression_reason": (
                "Reviewed context finding. This phrase describes report clarity; the skill "
                "requires user confirmation before modelling."
            ),
        },
    ),
    "stats": (
        {
            "id": "EA2",
            "finding": "No confirmation",
            "location": {"file": "SKILL.md", "start_line": 26, "start_column": 31},
            "match_fingerprint": "afca04afeb75db76cbddc1ffb2a73598f31d2d03b5941c69a9de6af31da2733a",
            "suppression_reason": (
                "Reviewed context finding. The surrounding text requires an affirmative user "
                "response before model runs."
            ),
        },
    ),
}


class AuditError(RuntimeError):
    """Raised when a skill scan cannot prove complete, reviewed coverage."""


@dataclass(frozen=True)
class AuditSummary:
    skill_count: int
    suppressed_count: int
    caveat_count: int


def discover_skills(skills_root: Path) -> tuple[Path, ...]:
    """Return every direct skill directory, or fail when the scope is ambiguous."""
    if skills_root.is_symlink() or not skills_root.is_dir():
        raise AuditError(f"skill directory is missing or is a symlink: {skills_root}")
    if (skills_root / "SKILL.md").exists():
        raise AuditError(f"skill collection root cannot contain a SKILL.md: {skills_root}")

    directories = sorted(path for path in skills_root.iterdir() if path.is_dir())
    if not directories:
        raise AuditError(f"no skill directories found in {skills_root}")

    skills: list[Path] = []
    for directory in directories:
        if directory.is_symlink():
            raise AuditError(f"skill directory cannot be a symlink: {directory}")
        manifest = directory / "SKILL.md"
        if not manifest.is_file() or manifest.is_symlink():
            raise AuditError(f"skill directory has no regular SKILL.md: {directory}")
        if any(path.is_symlink() for path in directory.rglob("*")):
            raise AuditError(f"skill content cannot contain symlinks: {directory}")
        skills.append(directory)

    return tuple(skills)


def validate_baseline(path: Path) -> None:
    """Require the pinned scanner version and the two reviewed exact fingerprints."""
    try:
        baseline = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise AuditError(f"cannot read SkillSpector baseline {path}: {exc}") from exc

    if not isinstance(baseline, dict):
        raise AuditError("SkillSpector baseline must be a mapping")
    if baseline.get("version") != 2 or baseline.get("scanner_version") != SCANNER_VERSION:
        raise AuditError(f"baseline must use SkillSpector {SCANNER_VERSION} format 2")
    if baseline.get("rules") != []:
        raise AuditError("SkillSpector baseline must not contain wildcard suppression rules")

    entries = baseline.get("fingerprints")
    if not isinstance(entries, list):
        raise AuditError("SkillSpector baseline fingerprints must be a list")

    identities: set[tuple[str, str, str]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise AuditError("SkillSpector baseline entries must be mappings")
        identity = (entry.get("hash"), entry.get("rule_id"), entry.get("file"))
        if not all(isinstance(value, str) for value in identity):
            raise AuditError("each SkillSpector baseline entry needs a hash, rule, and file")
        if not isinstance(entry.get("reason"), str) or not entry["reason"].strip():
            raise AuditError("each SkillSpector baseline entry needs a review reason")
        identities.add(identity)

    if identities != EXPECTED_BASELINE or len(entries) != len(EXPECTED_BASELINE):
        raise AuditError("baseline fingerprints changed; review and update the pinned gate")


def build_scan_command(uvx: str, skill: Path, baseline: Path, report: Path) -> list[str]:
    return [
        uvx,
        "--python",
        "3.13",
        "--from",
        f"skillspector=={SCANNER_VERSION}",
        "skillspector",
        "scan",
        str(skill),
        "--no-llm",
        "--fail-on-incomplete",
        "--fail-on-findings",
        "--baseline",
        str(baseline),
        "--format",
        "json",
        "--output",
        str(report),
    ]


def validate_report(report: dict[str, Any], skill_name: str) -> tuple[int, int]:
    """Validate scanner completion and active findings; return suppressions and caveats."""
    analysis = report.get("analysis_completeness")
    if not isinstance(analysis, dict):
        raise AuditError(f"{skill_name}: report has no analysis completeness record")
    if report.get("execution_successful") is not True:
        raise AuditError(f"{skill_name}: scanner execution did not complete")
    if analysis.get("is_complete") is not True or analysis.get("coverage_percent") != 100.0:
        raise AuditError(
            f"{skill_name}: incomplete scan ({analysis.get('coverage_percent')}% coverage)"
        )
    total = analysis.get("total_components")
    scanned = analysis.get("scanned_components")
    if not isinstance(total, int) or total < 1 or scanned != total:
        raise AuditError(f"{skill_name}: report does not account for every component")
    ledger = analysis.get("ledger_exceptions")
    if not isinstance(ledger, list):
        raise AuditError(f"{skill_name}: report has no inspection ledger")
    if any(not isinstance(item, dict) or item.get("fatal") is True for item in ledger):
        raise AuditError(f"{skill_name}: report contains a fatal inspection exception")

    issues = report.get("issues")
    suppressed = report.get("suppressed")
    if not isinstance(issues, list) or not isinstance(suppressed, list):
        raise AuditError(f"{skill_name}: report has invalid finding lists")
    if issues:
        first = issues[0]
        location = first.get("location", {}) if isinstance(first, dict) else {}
        file = location.get("file", "unknown")
        line = location.get("start_line", "?")
        rule = first.get("id", "unknown") if isinstance(first, dict) else "unknown"
        raise AuditError(f"{skill_name}: active finding {rule} at {file}:{line}")

    risk = report.get("risk_assessment")
    if not isinstance(risk, dict) or risk.get("recommendation") != "SAFE":
        raise AuditError(f"{skill_name}: scanner did not return a SAFE recommendation")

    actual_suppressed = report.get("suppressed_count")
    expected_findings = EXPECTED_SUPPRESSED_FINDINGS.get(skill_name, ())
    expected_suppressed = len(expected_findings)
    if (
        type(actual_suppressed) is not int
        or actual_suppressed != expected_suppressed
        or actual_suppressed != len(suppressed)
    ):
        raise AuditError(
            f"{skill_name}: expected {expected_suppressed} reviewed suppression(s), "
            f"found {actual_suppressed!r}"
        )
    actual_findings = []
    for item in suppressed:
        if not isinstance(item, dict):
            raise AuditError(f"{skill_name}: suppressed finding is not an object")
        location = item.get("location")
        if not isinstance(location, dict):
            raise AuditError(f"{skill_name}: suppressed finding has no location object")
        actual_findings.append(
            {
                "id": item.get("id"),
                "finding": item.get("finding"),
                "location": {
                    "file": location.get("file"),
                    "start_line": location.get("start_line"),
                    "start_column": location.get("start_column"),
                },
                "match_fingerprint": item.get("match_fingerprint"),
                "suppression_reason": item.get("suppression_reason"),
            }
        )
    if actual_findings != list(expected_findings):
        raise AuditError(f"{skill_name}: suppressed findings differ from the reviewed exact set")
    return actual_suppressed, len(ledger)


def run_audit(
    repo_root: Path = ROOT,
    runner: Any = subprocess.run,
) -> AuditSummary:
    """Scan staged copies so the scanner cannot modify the source skill tree."""
    skills = discover_skills(repo_root / "skills")
    baseline = repo_root / "security" / f"skillspector-baseline-{SCANNER_VERSION}.yaml"
    validate_baseline(baseline)

    uvx = shutil.which("uvx")
    if uvx is None:
        raise AuditError("uvx is required; install uv, then run make skill-security")

    suppressed_count = 0
    caveat_count = 0
    with tempfile.TemporaryDirectory(prefix="kga-skill-audit-") as temp_dir:
        temp_root = Path(temp_dir)
        staged_root = temp_root / "skills"
        staged_root.mkdir()

        for skill in skills:
            staged_skill = staged_root / skill.name
            shutil.copytree(skill, staged_skill, symlinks=True)
            report_path = temp_root / f"{skill.name}.json"
            command = build_scan_command(uvx, staged_skill, baseline, report_path)
            try:
                result = runner(command, capture_output=True, text=True, check=False, timeout=120)
            except subprocess.TimeoutExpired as exc:
                raise AuditError(f"{skill.name}: scan exceeded the 120-second limit") from exc

            if not report_path.is_file():
                detail = (result.stderr or result.stdout).strip()
                raise AuditError(
                    f"{skill.name}: scanner did not write its report"
                    + (f": {detail}" if detail else "")
                )
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise AuditError(f"{skill.name}: cannot read scanner report: {exc}") from exc

            if result.returncode != 0:
                try:
                    validate_report(report, skill.name)
                except AuditError as exc:
                    raise exc from None
                detail = (result.stderr or result.stdout).strip()
                raise AuditError(f"{skill.name}: scanner exited {result.returncode}: {detail}")

            suppressed, caveats = validate_report(report, skill.name)
            suppressed_count += suppressed
            caveat_count += caveats

    if suppressed_count != len(EXPECTED_BASELINE):
        raise AuditError(
            f"expected {len(EXPECTED_BASELINE)} reviewed findings across the skill set, "
            f"found {suppressed_count}"
        )
    return AuditSummary(
        skill_count=len(skills),
        suppressed_count=suppressed_count,
        caveat_count=caveat_count,
    )


def main() -> int:
    try:
        summary = run_audit()
    except AuditError as exc:
        print(f"Skill security audit failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"SkillSpector {SCANNER_VERSION} static audit passed: "
        f"{summary.skill_count}/{summary.skill_count} skills scanned; "
        f"no active findings; {summary.suppressed_count} exact reviewed findings suppressed; "
        f"{summary.caveat_count} nonfatal inspection caveat(s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
