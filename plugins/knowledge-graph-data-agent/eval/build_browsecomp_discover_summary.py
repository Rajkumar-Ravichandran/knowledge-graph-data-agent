#!/usr/bin/env python3
"""Build TraceBench schema_version 1 BrowseComp-Plus portable discover summary JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_STATUSES = frozenset({"completed", "failed", "max_tokens", "error", "unknown"})


def _load_rows(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("input must be a JSON object")
    if "query_results" not in raw:
        raise ValueError("input must include query_results[]")
    agent_label = raw.get("agent_label")
    retriever_label = raw.get("retriever_label")
    if not isinstance(agent_label, str) or not agent_label.strip():
        raise ValueError("agent_label must be a non-empty string")
    if not isinstance(retriever_label, str) or not retriever_label.strip():
        raise ValueError("retriever_label must be a non-empty string")
    query_results = raw["query_results"]
    if not isinstance(query_results, list) or not query_results:
        raise ValueError("query_results must be a non-empty array")
    normalized: list[dict[str, Any]] = []
    seen_query_ids: set[str] = set()
    seen_task_ids: set[str] = set()
    for index, row in enumerate(query_results, start=1):
        where = f"query_results[{index}]"
        if not isinstance(row, dict):
            raise ValueError(f"{where} must be an object")
        query_id = row.get("query_id")
        success = row.get("success")
        status = row.get("status", "unknown")
        retrieved_doc_count = row.get("retrieved_doc_count")
        if not isinstance(query_id, str) or not query_id.strip():
            raise ValueError(f"{where} query_id must be a non-empty string")
        if query_id in seen_query_ids:
            raise ValueError(f"duplicate query_id {query_id!r}")
        seen_query_ids.add(query_id)
        if type(success) is not bool:
            raise ValueError(f"{where} success must be a boolean")
        if not isinstance(status, str) or status not in _STATUSES:
            raise ValueError(f"{where} status must be one of {sorted(_STATUSES)}")
        if type(retrieved_doc_count) is not int or retrieved_doc_count < 0:
            raise ValueError(f"{where} retrieved_doc_count must be a non-negative int")
        task_id = row.get("task_id")
        if task_id is None:
            task_id = f"bc/query-{query_id}"
        elif not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(f"{where} task_id must be a non-empty string when provided")
        if task_id in seen_task_ids:
            raise ValueError(f"duplicate task_id {task_id!r}")
        seen_task_ids.add(task_id)
        out_row: dict[str, Any] = {
            "task_id": task_id,
            "query_id": query_id,
            "success": success,
            "status": status,
            "retrieved_doc_count": retrieved_doc_count,
        }
        for key in ("failure_reason", "tool_call_total"):
            val = row.get(key)
            if val is None:
                continue
            if key == "tool_call_total":
                if type(val) is not int or val < 0:
                    raise ValueError(
                        f"{where} tool_call_total must be a non-negative int when provided"
                    )
            elif not isinstance(val, str) or not val.strip():
                raise ValueError(f"{where} failure_reason must be a non-empty string when provided")
            out_row[key] = val
        normalized.append(out_row)
    judge_mode = raw.get("judge_mode", "offline_aggregate")
    if not isinstance(judge_mode, str) or not judge_mode.strip():
        raise ValueError("judge_mode must be a non-empty string when provided")
    return {
        "agent_label": agent_label,
        "retriever_label": retriever_label,
        "judge_mode": judge_mode,
        "task_results": normalized,
    }


def build_portable_summary(
    *,
    run_id: str,
    agent_label: str,
    retriever_label: str,
    task_results: list[dict[str, Any]],
    judge_mode: str = "offline_aggregate",
    benchmark_name: str = "BrowseComp-Plus",
) -> dict[str, Any]:
    failed = sum(1 for row in task_results if not row["success"])
    total = len(task_results)
    return {
        "schema_version": 1,
        "run_id": run_id,
        "benchmark_name": benchmark_name,
        "agent_label": agent_label,
        "retriever_label": retriever_label,
        "judge_mode": judge_mode,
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
        help="JSON with agent_label, retriever_label, query_results[]",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--benchmark-name", default="BrowseComp-Plus")
    args = parser.parse_args(argv)
    run_id = args.run_id.strip()
    benchmark_name = args.benchmark_name.strip()
    if not run_id:
        print(
            json.dumps({"status": "error", "error": "run_id must be a non-empty string"}),
            file=sys.stderr,
        )
        return 1
    if not benchmark_name:
        print(
            json.dumps({"status": "error", "error": "benchmark_name must be a non-empty string"}),
            file=sys.stderr,
        )
        return 1
    try:
        if args.rows.resolve() == args.out.resolve():
            raise ValueError("output path must not overwrite the input rows file")
    except OSError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 1
    try:
        loaded = _load_rows(args.rows)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 1
    payload = build_portable_summary(
        run_id=run_id,
        agent_label=loaded["agent_label"],
        retriever_label=loaded["retriever_label"],
        task_results=loaded["task_results"],
        judge_mode=loaded["judge_mode"],
        benchmark_name=benchmark_name,
    )
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 1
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
