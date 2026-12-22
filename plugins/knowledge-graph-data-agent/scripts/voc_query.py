#!/usr/bin/env python3
"""Voice-of-customer query CLI over the transcripts table.

Usage:
    voc_query.py encode "<query>"                 # query vector (TF-IDF terms or embedding)
    voc_query.py search "<query>" [--topic T] [-k 10]
    voc_query.py trending [--by topic|friction_point] [--grain W]
    voc_query.py friction [--as-of YYYY-MM-DD] [--recent-days 14]
    voc_query.py --health-check                   # readiness report, exit 1 if not ready

Common options: ``--db PATH`` (default: the demo warehouse), ``--backend tfidf|embedding|hybrid``,
``--json`` for machine-readable output.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from spa.analytics import has_module  # noqa: E402
from spa.paths import demo_db  # noqa: E402


def _default(o: Any) -> Any:
    if hasattr(o, "isoformat"):
        return o.isoformat()
    if hasattr(o, "item"):
        return o.item()
    return str(o)


def _emit(obj: Any, as_json: bool) -> None:
    import pandas as pd

    if as_json:
        if isinstance(obj, pd.DataFrame):
            obj = obj.to_dict(orient="records")
        print(json.dumps(obj, default=_default, indent=2))
    elif isinstance(obj, pd.DataFrame):
        print(obj.to_string(index=False) if not obj.empty else "(no rows)")
    else:
        print(obj)


def _index(args: argparse.Namespace) -> Any:
    from spa.voc.search import build_index
    from spa.voc.store import load_transcripts

    df = load_transcripts(
        args.db, start=getattr(args, "start", None), end=getattr(args, "end", None)
    )
    return build_index(df, backend=args.backend)


def cmd_encode(args: argparse.Namespace) -> int:
    if len(args.query.split()) < 2:
        print("warning: very short query; results may be poor", file=sys.stderr)
    vec = _index(args).encode(args.query)
    print(json.dumps(vec))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    from spa.voc.search import hits_to_frame

    hits = _index(args).search(args.query, k=args.k, topic=args.topic)
    _emit(hits_to_frame(hits), args.json)
    return 0 if hits else 2


def cmd_trending(args: argparse.Namespace) -> int:
    from spa.voc.store import load_transcripts
    from spa.voc.trending import detect_trending

    df = load_transcripts(args.db, start=args.start, end=args.end)
    out = detect_trending(
        df, by=args.by, grain=args.grain, baseline_periods=args.baseline, z_threshold=args.z
    )
    _emit(out, args.json)
    return 0


def cmd_friction(args: argparse.Namespace) -> int:
    from spa.voc.friction import monitor_friction, statuses_to_frame
    from spa.voc.store import load_transcripts

    df = load_transcripts(args.db)
    statuses = monitor_friction(
        df, as_of=args.as_of, recent_days=args.recent_days, baseline_days=args.baseline_days
    )
    _emit(statuses_to_frame(statuses), args.json)
    return 0


def health_check(db: str, backend: str) -> dict[str, Any]:
    """Readiness of the VOC stack: database, transcripts table, backend packages."""
    report: dict[str, Any] = {"db": db, "backend": backend, "checks": {}}
    checks = report["checks"]
    path = Path(db).expanduser()
    checks["database_exists"] = path.exists()
    checks["transcripts_rows"] = 0
    if path.exists():
        try:
            from spa.voc.store import load_transcripts

            checks["transcripts_rows"] = len(load_transcripts(path))
        except Exception as exc:  # report, never crash the health check
            # Database exception text may include connection details or warehouse values.
            checks["transcripts_error"] = type(exc).__name__
    checks["sentence_transformers"] = has_module("sentence_transformers")
    ready = checks["database_exists"] and checks["transcripts_rows"] > 0
    if backend in {"embedding", "hybrid"}:
        ready = ready and checks["sentence_transformers"]
    report["ready"] = bool(ready)
    if not ready:
        report["fix"] = "run scripts/voc_setup.sh" + (
            " --embeddings" if backend in {"embedding", "hybrid"} else ""
        )
    return report


def _common(suppress: bool) -> argparse.ArgumentParser:
    """Shared options; subcommand copies use SUPPRESS so they do not overwrite values given
    before the subcommand."""

    def d(value: Any) -> Any:
        return argparse.SUPPRESS if suppress else value

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=d(str(demo_db())), help="DuckDB file with transcripts")
    common.add_argument("--backend", choices=["tfidf", "embedding", "hybrid"], default=d("tfidf"))
    common.add_argument("--json", action="store_true", default=d(False), help="JSON output")
    common.add_argument("--start", default=d(None), help="first contact date (YYYY-MM-DD)")
    common.add_argument("--end", default=d(None), help="last contact date (YYYY-MM-DD)")
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _common(suppress=True)
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawTextHelpFormatter,
        parents=[_common(suppress=False)],
    )
    ap.add_argument("--health-check", action="store_true", help="report readiness and exit")
    sub = ap.add_subparsers(dest="command")

    p = sub.add_parser("encode", parents=[common], help="print the query vector as JSON")
    p.add_argument("query")
    p.set_defaults(func=cmd_encode)

    p = sub.add_parser("search", parents=[common], help="semantic search")
    p.add_argument("query")
    p.add_argument("-k", type=int, default=10)
    p.add_argument("--topic", default=None)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("trending", parents=[common], help="topics trending above baseline")
    p.add_argument("--by", default="topic", choices=["topic", "friction_point"])
    p.add_argument("--grain", default="W", choices=["D", "W", "M"])
    p.add_argument("--baseline", type=int, default=8, help="baseline periods")
    p.add_argument("--z", type=float, default=3.0, help="z threshold")
    p.set_defaults(func=cmd_trending)

    p = sub.add_parser("friction", parents=[common], help="friction-point monitor")
    p.add_argument("--as-of", default=None)
    p.add_argument("--recent-days", type=int, default=14)
    p.add_argument("--baseline-days", type=int, default=56)
    p.set_defaults(func=cmd_friction)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.health_check:
        report = health_check(args.db, args.backend)
        print(json.dumps(report, indent=2))
        return 0 if report["ready"] else 1
    if not getattr(args, "func", None):
        ap.print_help()
        return 2
    try:
        return int(args.func(args))
    except (FileNotFoundError, RuntimeError, ImportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
