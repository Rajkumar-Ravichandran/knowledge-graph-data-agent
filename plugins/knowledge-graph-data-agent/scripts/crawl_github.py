#!/usr/bin/env python3
"""Crawl a repository and stage knowledge graph drafts from what it finds.

    python scripts/crawl_github.py crawl <owner>/<repo> [--ref main] [--path sql/]
    python scripts/crawl_github.py crawl ./path/to/local/repo --dry-run
    python scripts/crawl_github.py list                 # crawl history + artifact status
    python scripts/crawl_github.py show <crawl-id>      # one crawl's stats and drafts

Only public repositories are fetched without credentials; set GITHUB_TOKEN for higher rate
limits. Re-crawls skip files whose content hash is unchanged (use --force to redo them).
Drafts land in knowledge_graph/_staged/; review them with `spa kg review`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from spa.crawler import Manifest, run_crawl
from spa.crawler.fetcher import FetchError
from spa.paths import KG_ROOT


def cmd_crawl(args: argparse.Namespace) -> int:
    include = [s.strip() for s in args.types.split(",")] if args.types else None
    try:
        report = run_crawl(
            args.source,
            kg_root=args.kg_root,
            manifest_path=args.manifest,
            ref=args.ref,
            subpath=args.path,
            include=include,
            force=args.force,
            dry_run=args.dry_run,
            max_files=args.max_files,
            dialect=args.dialect,
        )
    except FetchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    rec = report.record
    print(f"{rec.crawl_id}  {rec.source}@{rec.ref}{'  (dry run)' if rec.dry_run else ''}")
    print(json.dumps(rec.stats, indent=1))
    for f in report.facts if args.dry_run else []:
        tables = f.tables()
        if tables:
            print(f"  {f.path} [{f.category.value}]: {', '.join(tables)}")
    for a in rec.artifacts:
        print(f"  staged {a.change_type:6} {a.node_type:11} {a.node_id}  -> {a.draft_path}")
    for err in rec.errors:
        print(f"  warning: {err}", file=sys.stderr)
    if rec.artifacts:
        print("Next: spa kg review list   (approve or reject each draft)")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    manifest = Manifest.load(args.manifest)
    if manifest.refresh_status(args.kg_root or KG_ROOT):
        manifest.save(args.manifest)
    rows = manifest.summary()
    if not rows:
        print("no crawls recorded")
        return 0
    print(
        f"{'crawl':24} {'files':>6} {'fetched':>7} {'drafts':>6} {'staged':>6} "
        f"{'promoted':>8} {'rejected':>8}  source"
    )
    for r in rows:
        print(
            f"{r['crawl_id']:24} {r['files']:>6} {r['fetched']:>7} {r['artifacts']:>6} "
            f"{r['staged']:>6} {r['promoted']:>8} {r['rejected']:>8}  {r['source']}@{r['ref']}"
        )
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    manifest = Manifest.load(args.manifest)
    try:
        rec = manifest.get(args.crawl_id)
    except KeyError as e:
        print(f"error: {e.args[0]}", file=sys.stderr)
        return 1
    from dataclasses import asdict

    print(json.dumps(asdict(rec), indent=1))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", type=Path, default=None, help="default: $SPA_CRAWL_MANIFEST")
    ap.add_argument("--kg-root", type=Path, default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("crawl", help="crawl a GitHub repo (owner/repo) or a local path")
    c.add_argument("source")
    c.add_argument("--ref", default=None, help="branch, tag or commit (default branch if omitted)")
    c.add_argument("--path", default="", help="only crawl this subfolder")
    c.add_argument("--types", default=None, help="comma-separated extensions, e.g. sql,yaml,md")
    c.add_argument("--max-files", type=int, default=None)
    c.add_argument("--dialect", default=None, help="sqlglot dialect, e.g. spark, snowflake")
    c.add_argument("--force", action="store_true", help="re-extract unchanged files")
    c.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    c.set_defaults(func=cmd_crawl)
    sub.add_parser("list", help="crawl history").set_defaults(func=cmd_list)
    s = sub.add_parser("show", help="one crawl in detail")
    s.add_argument("crawl_id")
    s.set_defaults(func=cmd_show)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
