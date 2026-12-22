#!/usr/bin/env python3
"""Build TraceBench portable MCPMark task summary JSON for mcpmark-discover-import."""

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
    if "task_results" not in raw:
        raise ValueError("input must include task_results[]")
    model_name = raw.get("model_name")
    if not isinstance(model_name, str) or not model_name.strip():
        raise ValueError("model_name must be a non-empty string")
    mcpmark_verified = raw.get("mcpmark_verified", True)
    if type(mcpmark_verified) is not bool:
        raise ValueError("mcpmark_verified must be a boolean when provided")
    task_results = raw["task_results"]
    if not isinstance(task_results, list) or not task_results:
        raise ValueError("task_results must be a non-empty array")
    normalized: list[dict[str, Any]] = []
    for index, row in enumerate(task_results, start=1):
        where = f"task_results[{index}]"
        if not isinstance(row, dict):
            raise ValueError(f"{where} must be an object")
        task_name = row.get("task_name")
        success = row.get("success")
        if not isinstance(task_name, str) or not task_name.strip():
            raise ValueError(f"{where} task_name must be a non-empty string")
        if type(success) is not bool:
            raise ValueError(f"{where} success must be a boolean")
        category_id = row.get("category_id", "unknown")
        if not isinstance(category_id, str) or not category_id.strip():
            raise ValueError(f"{where} category_id must be a non-empty string when provided")
        out_row: dict[str, Any] = {
            "task_name": task_name,
            "success": success,
            "category_id": category_id,
        }
        verification_error = row.get("verification_error")
        if verification_error is not None:
            if not isinstance(verification_error, str) or not verification_error.strip():
                raise ValueError(
                    f"{where} verification_error must be a non-empty string when provided"
                )
            out_row["verification_error"] = verification_error
        normalized.append(out_row)
    return {
        "model_name": model_name,
        "mcpmark_verified": mcpmark_verified,
        "task_results": normalized,
    }


def build_portable_summary(
    *,
    run_id: str,
    model_name: str,
    task_results: list[dict[str, Any]],
    mcpmark_verified: bool = True,
) -> dict[str, Any]:
    failed = sum(1 for row in task_results if not row["success"])
    total = len(task_results)
    return {
        "run_id": run_id,
        "model_name": model_name,
        "mcpmark_verified": mcpmark_verified,
        "summary": {
            "total_tasks": total,
            "successful_tasks": total - failed,
            "failed_tasks": failed,
        },
        "task_results": task_results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--rows",
        type=Path,
        required=True,
        help="JSON with model_name, optional mcpmark_verified, task_results[]",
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
        model_name=loaded["model_name"],
        task_results=loaded["task_results"],
        mcpmark_verified=loaded["mcpmark_verified"],
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "ok",
                "out": str(args.out),
                "failed_tasks": payload["summary"]["failed_tasks"],
                "mcpmark_verified": payload["mcpmark_verified"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
