#!/usr/bin/env python3
"""Build TraceBench schema_version 1 DataAgentBench portable discover summary JSON."""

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
    if "query_results" not in raw:
        raise ValueError("input must include query_results[]")
    agent_label = raw.get("agent_label")
    if not isinstance(agent_label, str) or not agent_label.strip():
        raise ValueError("agent_label must be a non-empty string")
    hints_used = raw.get("hints_used")
    if hints_used is not None and type(hints_used) is not bool:
        raise ValueError("hints_used must be a boolean when provided")
    query_results = raw["query_results"]
    if not isinstance(query_results, list) or not query_results:
        raise ValueError("query_results must be a non-empty array")
    normalized: list[dict[str, Any]] = []
    for index, row in enumerate(query_results, start=1):
        where = f"query_results[{index}]"
        if not isinstance(row, dict):
            raise ValueError(f"{where} must be an object")
        task_id = row.get("task_id")
        dataset = row.get("dataset")
        query_id = row.get("query_id")
        success = row.get("success")
        if task_id is None:
            if not isinstance(dataset, str) or not dataset.strip():
                raise ValueError(f"{where} dataset must be a non-empty string when task_id omitted")
            if not isinstance(query_id, str) or not query_id.strip():
                raise ValueError(
                    f"{where} query_id must be a non-empty string when task_id omitted"
                )
            task_id = f"{dataset}/query{query_id}"
        elif not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(f"{where} task_id must be a non-empty string when provided")
        if not isinstance(dataset, str) or not dataset.strip():
            dataset = task_id.split("/", 1)[0]
        if not isinstance(query_id, str) or not query_id.strip():
            query_id = task_id.rsplit("/", 1)[-1].removeprefix("query")
        if type(success) is not bool:
            raise ValueError(f"{where} success must be a boolean")
        out_row: dict[str, Any] = {
            "task_id": task_id,
            "dataset": dataset,
            "query_id": query_id,
            "success": success,
        }
        for key in ("failure_reason", "pass_rate_runs"):
            val = row.get(key)
            if val is None:
                continue
            if key == "pass_rate_runs":
                if not isinstance(val, (int, float)) or val < 0 or val > 1:
                    raise ValueError(f"{where} pass_rate_runs must be in [0, 1] when provided")
            elif not isinstance(val, str) or not val.strip():
                raise ValueError(f"{where} failure_reason must be a non-empty string when provided")
            out_row[key] = val
        normalized.append(out_row)
    failed = sum(1 for row in normalized if not row["success"])
    total = len(normalized)
    return {
        "agent_label": agent_label,
        "hints_used": hints_used,
        "task_results": normalized,
        "summary": {
            "total_tasks": total,
            "successful_tasks": total - failed,
            "failed_tasks": failed,
        },
    }


def build_portable_summary(
    *,
    run_id: str,
    agent_label: str,
    task_results: list[dict[str, Any]],
    hints_used: bool | None,
    benchmark_name: str = "DataAgentBench",
) -> dict[str, Any]:
    failed = sum(1 for row in task_results if not row["success"])
    total = len(task_results)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "benchmark_name": benchmark_name,
        "agent_label": agent_label,
        "summary": {
            "total_tasks": total,
            "successful_tasks": total - failed,
            "failed_tasks": failed,
        },
        "task_results": task_results,
    }
    if hints_used is not None:
        payload["hints_used"] = hints_used
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--rows", type=Path, required=True, help="JSON with agent_label and query_results[]"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--benchmark-name", default="DataAgentBench")
    args = parser.parse_args(argv)
    try:
        loaded = _load_rows(args.rows)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 1
    payload = build_portable_summary(
        run_id=args.run_id,
        agent_label=loaded["agent_label"],
        task_results=loaded["task_results"],
        hints_used=loaded.get("hints_used"),
        benchmark_name=args.benchmark_name,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "ok",
                "out": str(args.out),
                "failed_tasks": payload["summary"]["failed_tasks"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
