#!/usr/bin/env python3
"""Export a TraceBench context-benchmark JSON file from tool output on disk."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from spa.util.tracebench_context import build_context_case, wrap_benchmark


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-id", required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--input", type=Path, required=True, help="raw tool output text file")
    parser.add_argument(
        "--evidence",
        action="append",
        default=[],
        dest="required_evidence",
        help="required substring (repeatable)",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.required_evidence:
        parser.error("at least one --evidence is required")
    full_text = args.input.read_text(encoding="utf-8")
    case = build_context_case(args.case_id, full_text, args.required_evidence)
    benchmark = wrap_benchmark(args.benchmark_id, [case])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(benchmark, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "ok", "out": str(args.out), "case_id": args.case_id}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())