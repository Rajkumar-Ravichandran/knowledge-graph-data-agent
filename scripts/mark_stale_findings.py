#!/usr/bin/env python3
"""Mark old findings `status: stale` so the agent stops citing them as current.

    python scripts/mark_stale_findings.py                 # dry run: list what would change
    python scripts/mark_stale_findings.py --apply         # rewrite the status line in place
    python scripts/mark_stale_findings.py --days 60 --as-of 2026-03-01

Only `active` findings older than `--days` (default 90) change. The edit touches one
frontmatter line; everything else in the file is preserved byte for byte.
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

from spa.kg.freshness import FINDING_STALE_DAYS, set_frontmatter_field, stale_findings
from spa.kg.loader import load_graph


def mark(kg_root: Path | None, days: int, today: dt.date, apply: bool) -> list[tuple[str, str]]:
    changes = []
    for f in stale_findings(load_graph(kg_root), today, days):
        text = f.path.read_text(encoding="utf-8")
        new, changed = set_frontmatter_field(text, "status", "stale")
        if changed:
            changes.append((f.id, f.reason))
            if apply:
                f.path.write_text(new, encoding="utf-8")
    return changes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--days", type=int, default=FINDING_STALE_DAYS)
    ap.add_argument("--as-of", type=dt.date.fromisoformat, default=None)
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    args = ap.parse_args(argv)
    changes = mark(args.kg_root, args.days, args.as_of or dt.date.today(), args.apply)
    verb = "marked" if args.apply else "would mark"
    for node_id, reason in changes:
        print(f"{verb} stale: {node_id} ({reason})")
    print(
        f"{len(changes)} finding(s) {verb} stale" + ("" if args.apply else "; re-run with --apply")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
