#!/usr/bin/env python3
"""Import a portable AutoFA discover export via TraceBench CLI."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from subprocess_env import isolated_python_env  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--discover-out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.export = args.export.resolve()
    args.discover_out = args.discover_out.resolve()

    tracebench_root = Path(os.environ.get("TRACEBENCH_ROOT", ROOT.parent / "TraceBench")).resolve()
    tracebench_src = tracebench_root / "src"
    if not tracebench_src.is_dir():
        print("TraceBench sibling missing; cannot run autofa-discover-import", file=sys.stderr)
        return 2

    env = isolated_python_env(tracebench_src)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "tracebench",
            "autofa-discover-import",
            str(args.export),
            "--json-out",
            str(args.discover_out),
        ],
        cwd=tracebench_root,
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr or proc.stdout)
        return proc.returncode
    payload = json.loads(args.discover_out.read_text(encoding="utf-8"))
    if payload.get("producer") != "tracebench.autofa-discover-import":
        print("unexpected discover producer", file=sys.stderr)
        return 1
    findings = len(payload.get("findings", []))
    ship_receipt_path = args.discover_out.with_name("ship-receipt.json")
    ship = subprocess.run(
        [
            sys.executable,
            "-m",
            "tracebench",
            "discover-ship-gate",
            str(args.discover_out),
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
    if findings and receipt.get("decision") == "abstain_review":
        print(f"autofa discover ok: {findings} finding(s); ship=abstain_review")
        return 0
    if not findings and receipt.get("decision") == "ship":
        print("autofa discover ok: no findings; ship")
        return 0
    print(f"unexpected ship decision: {receipt.get('decision')}", file=sys.stderr)
    return ship.returncode or 1


if __name__ == "__main__":
    raise SystemExit(main())
