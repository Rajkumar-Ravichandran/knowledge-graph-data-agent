#!/usr/bin/env python3
"""Report what is out of date: warehouse tables, unverified KG nodes, and the Neo4j cache.

    python scripts/check_freshness.py                  # tables in the demo warehouse + KG nodes
    python scripts/check_freshness.py --as-of 2026-01-01 --node-days 90
    python scripts/check_freshness.py --json

Table freshness compares each table node's newest `date_column` value with `--as-of` (default
today) against a budget set by its `refresh` field (daily: warn after 2 days, critical after 7).
Exit 1 if any table is critical, or with --strict if anything is stale at all.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import asdict
from pathlib import Path

from spa.kg.freshness import NODE_STALE_DAYS, duckdb_probe_fns, probe_tables, stale_nodes
from spa.kg.loader import load_graph
from spa.paths import demo_db


def _table(rows: list[tuple[str, ...]], headers: tuple[str, ...]) -> str:
    widths = [
        max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)
    ]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    return "\n".join(
        [fmt.format(*headers), fmt.format(*("-" * w for w in widths))]
        + [fmt.format(*r) for r in rows]
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--db", type=Path, default=None, help="DuckDB file (default: demo warehouse)")
    ap.add_argument("--as-of", type=dt.date.fromisoformat, default=None)
    ap.add_argument("--node-days", type=int, default=NODE_STALE_DAYS)
    ap.add_argument("--skip-tables", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 1 on any staleness")
    args = ap.parse_args(argv)
    today = args.as_of or dt.date.today()
    graph = load_graph(args.kg_root)

    probes = []
    db = Path(args.db or demo_db())
    if not args.skip_tables:
        if db.exists():
            query, columns_of, close = duckdb_probe_fns(db)
            try:
                probes = probe_tables(graph, query, columns_of, today)
            finally:
                close()
        else:
            print(
                f"note: no warehouse at {db}; skipping table checks (spa data generate)",
                file=sys.stderr,
            )
    nodes = stale_nodes(graph, today, args.node_days)

    if args.json:
        print(
            json.dumps(
                {"tables": [asdict(p) for p in probes], "stale_nodes": [asdict(n) for n in nodes]},
                default=str,
                indent=1,
            )
        )
    else:
        if probes:
            print(
                _table(
                    [
                        (
                            p.id,
                            str(p.max_date or "n/a"),
                            str(p.days_stale if p.days_stale is not None else "n/a"),
                            p.refresh,
                            p.status.upper()
                            + (
                                f" ({'; '.join(message for message in (p.warning, p.error) if message)})"
                                if p.warning or p.error
                                else ""
                            ),
                        )
                        for p in probes
                    ],
                    ("table", "max date", "days", "refresh", "status"),
                )
            )
            print()
        print(f"{len(nodes)} node(s) not verified in {args.node_days} days")
        for n in nodes:
            print(f"  {n.type:16} {n.id:32} {n.reason}")

    critical = any(p.status in {"critical", "error"} for p in probes)
    stale = critical or any(p.status == "warn" for p in probes) or bool(nodes)
    return 1 if critical or (args.strict and stale) else 0


if __name__ == "__main__":
    raise SystemExit(main())
