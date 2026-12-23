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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--discover-out", type=Path, required=True)
    args = parser.parse_args(argv)

    tracebench_root = Path(os.environ.get("TRACEBENCH_ROOT", ROOT.parent / "TraceBench"))
    tracebench_src = tracebench_root / "src"
    if not tracebench_src.is_dir():
        print("TraceBench sibling missing; cannot run autofa-discover-import", file=sys.stderr)
        return 2

    env = os.environ.copy()
    env["PYTHONPATH"] = str(tracebench_src) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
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
    print(f"autofa discover ok: {len(payload.get('findings', []))} finding(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())