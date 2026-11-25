#!/usr/bin/env python3
"""Thin wrapper: `python scripts/kg_review.py ARGS` is the same as `spa kg review ARGS`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from spa.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(["kg", "review", *sys.argv[1:]]))
