#!/usr/bin/env python3
"""Draft knowledge-graph friction-point nodes from the VOC transcripts.

Runs the friction monitor and writes one staged draft per friction point that deserves a
node (by default: status ``emerging`` or ``elevated``, or among the top-N by recent volume) to
``knowledge_graph/_staged/friction-points/<id>.md``. Drafts are ``reference`` nodes with
``reference_kind: friction-point`` and a ``staging`` block, so they go through the normal
review flow (``spa kg review``) before landing in ``reference/friction-points/``. Live nodes
are never written by this script.

Usage:
    generate_friction_point_nodes.py --dry-run
    generate_friction_point_nodes.py [--db PATH] [--as-of YYYY-MM-DD] [--top 5] [--out DIR]
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import date
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from spa.paths import KG_ROOT, demo_db  # noqa: E402
from spa.voc.friction import FrictionStatus, monitor_friction  # noqa: E402

TARGET_DIR = "reference/friction-points"


def default_out_dir() -> Path:
    return Path(KG_ROOT) / "_staged" / "friction-points"


def node_id(status: FrictionStatus) -> str:
    return f"fp-{status.slug}"


def select(statuses: list[FrictionStatus], top: int) -> list[FrictionStatus]:
    """Emerging/elevated friction points plus the ``top`` largest by recent volume."""
    flagged = [s for s in statuses if s.status in ("emerging", "elevated")]
    biggest = sorted(statuses, key=lambda s: -s.recent_count)[:top]
    seen: set[str] = set()
    out = []
    for s in flagged + biggest:
        if s.friction_point not in seen:
            seen.add(s.friction_point)
            out.append(s)
    return out


def _fmt(x: float, pct: bool = False) -> str:
    if not math.isfinite(x):
        return "n/a"
    return f"{x:.1%}" if pct else f"{x:.2f}"


def render(status: FrictionStatus, run_date: date, existing: set[str]) -> str:
    """Markdown for one staged friction-point draft."""
    nid = node_id(status)
    related = [r for r in ("contact-driver-taxonomy",) if r in existing]
    meta = {
        "id": nid,
        "title": f"Friction point: {status.friction_point.replace('_', ' ')}",
        "type": "reference",
        "reference_kind": "friction-point",
        "topic": status.topic,
        "monitor_status": status.status,
        "last_verified": run_date.isoformat(),
        "related": related,
        "staging": {
            "change_type": "new",
            "target_node": f"{TARGET_DIR}/{nid}.md",
            "evidence": (
                f"VOC friction monitor: {status.recent_count} contacts in the recent "
                f"window vs {status.baseline_per_day:.2f}/day baseline "
                f"(z={_fmt(status.z)})"
            ),
            "proposed": run_date.isoformat(),
        },
    }
    lift = "new (no baseline)" if not math.isfinite(status.lift) else f"{status.lift:.2f}x"
    phrases = "\n".join(f"- {p}" for p in status.key_phrases) or "- (none extracted)"
    examples = ", ".join(str(c) for c in status.example_contact_ids) or "(none)"
    body = f"""
## Purpose

Tracks the **{status.friction_point.replace("_", " ")}** friction point within the
`{status.topic}` contact topic, so analyses can cite it by id instead of re-deriving it from
transcripts.

## Current signal

| Measure | Value |
|---|---|
| Monitor status | {status.status} |
| Recent contacts | {status.recent_count} ({status.recent_per_day:.2f}/day) |
| Baseline | {status.baseline_count} ({status.baseline_per_day:.2f}/day) |
| Lift | {lift} |
| Poisson z | {_fmt(status.z)} |
| Unresolved share (recent) | {_fmt(status.unresolved_share, pct=True)} |
| Transferred share (recent) | {_fmt(status.transferred_share, pct=True)} |

## Customer language

{phrases}

Example contact ids: {examples}

## Caveats

Generated from synthetic transcripts by `scripts/generate_friction_point_nodes.py`. Counts
cover the sampled transcripts only, not every contact. Review before approving.
"""
    return "---\n" + yaml.safe_dump(meta, sort_keys=False).strip() + "\n---\n" + body.lstrip("\n")


def existing_ids(kg_root: Path) -> set[str]:
    return {p.stem for p in kg_root.rglob("*.md") if not p.name.startswith("_")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--db", default=str(demo_db()))
    ap.add_argument("--as-of", default=None, help="end of the recent window (default: latest)")
    ap.add_argument("--recent-days", type=int, default=14)
    ap.add_argument("--baseline-days", type=int, default=56)
    ap.add_argument("--top", type=int, default=5, help="also draft the N largest by volume")
    ap.add_argument("--out", default=None, help="output dir (default: KG _staged/friction-points)")
    ap.add_argument("--dry-run", action="store_true", help="list drafts without writing")
    args = ap.parse_args(argv)

    from spa.voc.store import load_transcripts

    try:
        df = load_transcripts(args.db)
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    statuses = monitor_friction(
        df, as_of=args.as_of, recent_days=args.recent_days, baseline_days=args.baseline_days
    )
    chosen = select(statuses, args.top)
    out_dir = Path(args.out) if args.out else default_out_dir()
    run_date = date.today()
    known = existing_ids(Path(KG_ROOT))
    for s in chosen:
        path = out_dir / f"{node_id(s)}.md"
        if args.dry_run:
            print(f"[dry-run] {path}  ({s.status}, recent={s.recent_count}, z={_fmt(s.z)})")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(s, run_date, known), encoding="utf-8")
        print(f"wrote {path}")
    print(f"{len(chosen)} draft(s) from {len(statuses)} friction point(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
