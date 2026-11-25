#!/usr/bin/env python3
"""Fail when maintainer-only files that must not ship are still in the tree."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BLOCKERS = (
    "PLAN.md",
    "PARITY.md",
)


def main() -> int:
    present = [name for name in BLOCKERS if (REPO / name).is_file()]
    if present:
        print("publish gate FAILED: remove maintainer files before a public push:", file=sys.stderr)
        for name in present:
            print(f"  - {name}", file=sys.stderr)
        print("See docs/PUBLISH.md", file=sys.stderr)
        return 1
    print("publish gate ok: no maintainer-only root files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
