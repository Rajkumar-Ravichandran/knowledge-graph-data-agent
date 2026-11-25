#!/usr/bin/env python3
"""Check that the Neo4j graph matches the markdown knowledge graph.

Compares node counts per type and edge counts per relationship with what `migrate_kg.py`
would load today, and checks that no scaffolding (`_templates/`, `_staged/`) leaked in.
Exit 0 when everything matches, 1 on any mismatch, 2 when Neo4j is not configured.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_server.kgstore import default_kg_root  # noqa: E402
from mcp_server.migrate_kg import plan_migration  # noqa: E402
from mcp_server.neo4j_store import Neo4jNotConfigured, get_driver  # noqa: E402


def actual_counts(driver, database: str | None = None) -> tuple[dict, dict, list[str]]:
    with driver.session(database=database) as s:
        by_type = {
            r["t"]: r["c"] for r in s.run("MATCH (n:KGNode) RETURN n.type AS t, count(*) AS c")
        }
        by_rel = {
            r["r"]: r["c"]
            for r in s.run("MATCH (:KGNode)-[r]->(:KGNode) RETURN type(r) AS r, count(*) AS c")
        }
        leaked = [
            r["id"]
            for r in s.run(
                "MATCH (n:KGNode) WHERE n.path STARTS WITH '_' OR n.path CONTAINS '/_' RETURN n.id AS id"
            )
        ]
    return by_type, by_rel, leaked


def compare(expected: dict[str, int], actual: dict[str, int]) -> list[str]:
    problems = []
    for key in sorted(set(expected) | set(actual)):
        e, a = expected.get(key, 0), actual.get(key, 0)
        if e != a:
            problems.append(f"{key}: expected {e}, found {a}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    args = ap.parse_args(argv)
    plan = plan_migration(Path(args.kg_root or default_kg_root()))
    try:
        driver = get_driver()
    except Neo4jNotConfigured as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:
        by_type, by_rel, leaked = actual_counts(driver)
    finally:
        driver.close()
    problems = [f"nodes {p}" for p in compare(plan.counts_by_type(), by_type)]
    problems += [f"edges {p}" for p in compare(plan.counts_by_rel(), by_rel)]
    problems += [f"scaffolding leaked into the graph: {i}" for i in leaked]
    for p in problems:
        print(f"MISMATCH {p}")
    if not problems:
        print(f"OK: {len(plan.nodes)} nodes and {len(plan.edges)} edges match the markdown KG")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
