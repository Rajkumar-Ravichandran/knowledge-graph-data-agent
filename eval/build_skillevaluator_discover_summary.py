#!/usr/bin/env python3
"""Build TraceBench schema_version 1 SkillEvaluator portable discover summary JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _load_rows(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("input must be a JSON object")
    if "skill_results" not in raw:
        raise ValueError("input must include skill_results[]")
    evaluator_version = raw.get("evaluator_version", "unknown")
    if not isinstance(evaluator_version, str) or not evaluator_version.strip():
        raise ValueError("evaluator_version must be a non-empty string when provided")
    skill_results = raw["skill_results"]
    if not isinstance(skill_results, list) or not skill_results:
        raise ValueError("skill_results must be a non-empty array")
    normalized: list[dict[str, Any]] = []
    for index, row in enumerate(skill_results, start=1):
        where = f"skill_results[{index}]"
        if not isinstance(row, dict):
            raise ValueError(f"{where} must be an object")
        skill_id = row.get("skill_id")
        success = row.get("success")
        tier = row.get("tier", 1)
        if not isinstance(skill_id, str) or not skill_id.strip():
            raise ValueError(f"{where} skill_id must be a non-empty string")
        if type(success) is not bool:
            raise ValueError(f"{where} success must be a boolean")
        if type(tier) is not int or tier not in (1, 2, 3):
            raise ValueError(f"{where} tier must be 1, 2, or 3")
        out_row: dict[str, Any] = {
            "skill_id": skill_id,
            "success": success,
            "tier": tier,
        }
        # Free-text failure reasons can contain private data from native reports.
        # Keep only structured, bounded labels in the portable summary.
        for key in ("finding_id", "severity"):
            val = row.get(key)
            if val is None:
                continue
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{where} {key} must be a non-empty string when provided")
            out_row[key] = val
        normalized.append(out_row)
    failed = sum(1 for row in normalized if not row["success"])
    total = len(normalized)
    return {
        "evaluator_version": evaluator_version,
        "skill_results": normalized,
        "summary": {
            "total_skills": total,
            "successful_skills": total - failed,
            "failed_skills": failed,
        },
    }


def build_portable_summary(
    *,
    run_id: str,
    evaluator_version: str,
    skill_results: list[dict[str, Any]],
) -> dict[str, Any]:
    safe_rows = [
        {
            key: row[key]
            for key in ("skill_id", "success", "tier", "finding_id", "severity")
            if key in row
        }
        for row in skill_results
    ]
    failed = sum(1 for row in safe_rows if not row["success"])
    total = len(safe_rows)
    return {
        "schema_version": 1,
        "run_id": run_id,
        "evaluator_version": evaluator_version,
        "summary": {
            "total_skills": total,
            "successful_skills": total - failed,
            "failed_skills": failed,
        },
        "skill_results": safe_rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-id", required=True, help="portable summary run_id (e.g. ci matrix id)"
    )
    parser.add_argument(
        "--rows",
        type=Path,
        required=True,
        help="JSON with evaluator_version and skill_results[] (see examples/skillevaluator/)",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        loaded = _load_rows(args.rows)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 1
    payload = build_portable_summary(
        run_id=args.run_id,
        evaluator_version=loaded["evaluator_version"],
        skill_results=loaded["skill_results"],
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "ok",
                "out": str(args.out),
                "failed_skills": payload["summary"]["failed_skills"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
