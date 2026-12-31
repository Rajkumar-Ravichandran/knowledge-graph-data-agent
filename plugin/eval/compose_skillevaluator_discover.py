#!/usr/bin/env python3
"""Build portable summary and optionally import into TraceBench discover."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from subprocess_env import isolated_python_env  # noqa: E402

from eval.build_skillevaluator_discover_summary import (  # noqa: E402
    _load_rows,
    build_portable_summary,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--portable-out", type=Path, required=True)
    parser.add_argument(
        "--tracebench-discover-out",
        type=Path,
        help="when set and TraceBench present, run skillevaluator-discover-import",
    )
    parser.add_argument(
        "--require-pass",
        action="store_true",
        help="exit 1 when any skill failed tier-1",
    )
    args = parser.parse_args(argv)
    args.portable_out = args.portable_out.resolve()
    if args.tracebench_discover_out is not None:
        args.tracebench_discover_out = args.tracebench_discover_out.resolve()

    loaded = _load_rows(args.rows)
    portable = build_portable_summary(
        run_id=args.run_id,
        evaluator_version=loaded["evaluator_version"],
        skill_results=loaded["skill_results"],
    )
    args.portable_out.parent.mkdir(parents=True, exist_ok=True)
    args.portable_out.write_text(json.dumps(portable, indent=2) + "\n", encoding="utf-8")

    failed = portable["summary"]["failed_skills"]
    if args.require_pass and failed:
        print(f"tier-1 compose: {failed} failed skill(s)", file=sys.stderr)
        return 1

    if args.tracebench_discover_out is None:
        return 0

    tracebench_root = Path(os.environ.get("TRACEBENCH_ROOT", ROOT.parent / "TraceBench")).resolve()
    tracebench_src = tracebench_root / "src"
    if not tracebench_src.is_dir():
        print(
            "TraceBench sibling missing; requested discover output was not written",
            file=sys.stderr,
        )
        return 2

    env = isolated_python_env(tracebench_src)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "tracebench",
            "skillevaluator-discover-import",
            str(args.portable_out),
            "--json-out",
            str(args.tracebench_discover_out),
        ],
        cwd=tracebench_root,
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr or proc.stdout)
        return proc.returncode
    discover = json.loads(args.tracebench_discover_out.read_text(encoding="utf-8"))
    if args.require_pass and discover.get("gate_status") != "pass":
        return 1

    ship_receipt_path = args.tracebench_discover_out.with_name("ship-receipt.json")
    ship = subprocess.run(
        [
            sys.executable,
            "-m",
            "tracebench",
            "discover-ship-gate",
            str(args.tracebench_discover_out),
            "--json-out",
            str(ship_receipt_path),
        ],
        cwd=tracebench_root,
        env=env,
        capture_output=True,
        text=True,
    )
    if not ship_receipt_path.is_file():
        sys.stderr.write(ship.stderr or ship.stdout)
        return ship.returncode or 1
    receipt = json.loads(ship_receipt_path.read_text(encoding="utf-8"))
    if args.require_pass:
        return 0 if receipt.get("passed") else 1
    expected = "hold" if failed else "ship"
    if receipt.get("decision") != expected:
        print(
            f"unexpected ship decision: {receipt.get('decision')} (expected {expected})",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
