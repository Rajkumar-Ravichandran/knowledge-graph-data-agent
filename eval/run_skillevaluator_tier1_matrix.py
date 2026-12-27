#!/usr/bin/env python3
"""Run SkillEvaluator tier-1 on packaged skills and emit discover rows JSON."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.skillevaluator_catalog import (  # noqa: E402
    TIER1_SKILL_IDS,
    assert_catalog_matches_disk,
    discover_skill_ids,
)
from eval.skillevaluator_report_row import (  # noqa: E402
    load_native_report,
    portable_row_from_native_report,
)


def _latest_json_report(output_dir: Path) -> Path:
    candidates = sorted(output_dir.glob("skillevaluator-output-*.json"))
    if not candidates:
        raise FileNotFoundError(f"no skillevaluator JSON report under {output_dir}")
    return candidates[-1]


def validate_skill(
    skill_id: str,
    *,
    skills_dir: Path,
    output_dir: Path,
    skillevaluator_bin: str,
) -> tuple[int, Path]:
    target = skills_dir / skill_id
    if not (target / "SKILL.md").is_file():
        raise FileNotFoundError(f"missing skill manifest: {target / 'SKILL.md'}")
    output_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            skillevaluator_bin,
            "validate",
            str(target),
            "--tiers",
            "1",
            "-r",
            "json",
            "--output-dir",
            str(output_dir),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    report_path = _latest_json_report(output_dir)
    return proc.returncode, report_path


def build_rows(
    skill_ids: list[str],
    *,
    skills_dir: Path,
    work_dir: Path,
    skillevaluator_bin: str,
    dry_run: bool,
) -> dict:
    skill_results: list[dict] = []
    evaluator_version = "unknown"
    for skill_id in skill_ids:
        skill_out = work_dir / skill_id
        if dry_run:
            skill_results.append({"skill_id": skill_id, "success": True, "tier": 1})
            continue
        code, report_path = validate_skill(
            skill_id,
            skills_dir=skills_dir,
            output_dir=skill_out,
            skillevaluator_bin=skillevaluator_bin,
        )
        report = load_native_report(report_path)
        if isinstance(report.get("version"), str):
            evaluator_version = report["version"]
        row = portable_row_from_native_report(skill_id, report)
        if code != 0 and row["success"]:
            row = {
                **row,
                "success": False,
                "failure_reason": f"skillevaluator exit {code}",
            }
        skill_results.append(row)
    failed = sum(1 for row in skill_results if not row["success"])
    return {
        "evaluator_version": evaluator_version,
        "skill_results": skill_results,
        "summary": {
            "total_skills": len(skill_results),
            "successful_skills": len(skill_results) - failed,
            "failed_skills": failed,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skills-dir", type=Path, default=ROOT / "skills")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "output" / "skillevaluator-matrix")
    parser.add_argument("--out", type=Path, required=True, help="discover-rows JSON path")
    parser.add_argument(
        "--skill", action="append", dest="skills", help="repeatable; default all catalog"
    )
    parser.add_argument("--dry-run", action="store_true", help="emit all success without CLI")
    parser.add_argument(
        "--skillevaluator-bin",
        default="skillevaluator",
        help="skillevaluator executable on PATH",
    )
    parser.add_argument(
        "--check-catalog",
        action="store_true",
        help="fail when skills/ drifts from eval/skillevaluator_catalog.py",
    )
    args = parser.parse_args(argv)

    if args.check_catalog:
        assert_catalog_matches_disk()

    skill_ids = args.skills or list(TIER1_SKILL_IDS)
    disk = discover_skill_ids(args.skills_dir)
    missing = [sid for sid in skill_ids if sid not in disk]
    if missing:
        print(f"skills not found under {args.skills_dir}: {missing}", file=sys.stderr)
        return 2

    payload = build_rows(
        skill_ids,
        skills_dir=args.skills_dir,
        work_dir=args.work_dir,
        skillevaluator_bin=args.skillevaluator_bin,
        dry_run=args.dry_run,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if payload["summary"]["failed_skills"]:
        print(
            f"{payload['summary']['failed_skills']} skill(s) failed tier-1",
            file=sys.stderr,
        )
        return 1
    print(
        f"tier-1 ok: {payload['summary']['successful_skills']}/"
        f"{payload['summary']['total_skills']} skills",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
