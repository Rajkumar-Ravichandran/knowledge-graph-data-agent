#!/usr/bin/env python3
"""Compose tier-1 SkillEvaluator rows into portable + AutoFA discover artifacts."""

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

from eval.build_autofa_discover_export import build_autofa_export
from eval.build_skillevaluator_discover_summary import _load_rows, build_portable_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--require-tier1-pass",
        action="store_true",
        help="exit 1 when any skill failed tier-1",
    )
    parser.add_argument(
        "--tracebench-import",
        action="store_true",
        help="run TraceBench discover imports when sibling repo is present",
    )
    args = parser.parse_args(argv)

    loaded = _load_rows(args.rows)
    failed = loaded["summary"]["failed_skills"]
    if args.require_tier1_pass and failed:
        print(f"{failed} tier-1 failure(s)", file=sys.stderr)
        return 1

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    portable = build_portable_summary(
        run_id=args.run_id,
        evaluator_version=loaded["evaluator_version"],
        skill_results=loaded["skill_results"],
    )
    portable_path = out_dir / "skillevaluator-portable.json"
    portable_path.write_text(json.dumps(portable, indent=2) + "\n", encoding="utf-8")

    autofa_path = out_dir / "autofa-export.json"
    if failed:
        export = build_autofa_export(loaded, export_id=f"{args.run_id}-autofa")
        autofa_path.write_text(json.dumps(export, indent=2) + "\n", encoding="utf-8")
        print(f"wrote AutoFA export ({len(export['cards'])} cards)")
    else:
        print("tier-1 all pass; skipped AutoFA export (requires failure rows)")

    if not args.tracebench_import:
        return 0

    tracebench_root = Path(os.environ.get("TRACEBENCH_ROOT", ROOT.parent / "TraceBench"))
    tracebench_src = tracebench_root / "src"
    if not tracebench_src.is_dir():
        print("TraceBench missing; artifacts only", file=sys.stderr)
        return 0

    env = os.environ.copy()
    env["PYTHONPATH"] = str(tracebench_src) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )

    def _import(cmd: list[str], out_path: Path) -> int:
        proc = subprocess.run(
            [sys.executable, "-m", "tracebench", *cmd, "--json-out", str(out_path)],
            cwd=tracebench_root,
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr or proc.stdout)
        return proc.returncode

    code = _import(
        ["skillevaluator-discover-import", str(portable_path)],
        out_dir / "skillevaluator-discover.json",
    )
    if code != 0:
        return code
    if autofa_path.is_file():
        code = _import(
            ["autofa-discover-import", str(autofa_path)],
            out_dir / "autofa-discover.json",
        )
        if code != 0:
            return code
    print("TraceBench discover imports ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())