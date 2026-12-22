#!/usr/bin/env python3
"""Score human-reviewed outcomes for the offline prompt-boundary probe suite."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from spa.evals.prompt_boundary import (
    PromptBoundaryError,
    load_observations,
    load_suite,
    render_markdown,
    score,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SUITE = ROOT / "eval" / "prompt_boundary_probes.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path, help="reviewed JSONL outcomes")
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--bootstrap-replicates", type=int, default=2_000)
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise PromptBoundaryError("Output directory already exists. Choose a new path.")
        suite = load_suite(args.suite)
        observations = load_observations(args.observations)
        result = score(
            suite,
            observations,
            seed=args.seed,
            bootstrap_replicates=args.bootstrap_replicates,
        )
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "score.json").write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        (args.out / "score.md").write_text(render_markdown(result), encoding="utf-8")
    except (PromptBoundaryError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Scored {result['scored_observations']}/{result['expected_observations']} observations")
    print(f"Report: {args.out / 'score.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
