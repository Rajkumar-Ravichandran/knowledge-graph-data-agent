#!/usr/bin/env python3
"""Load the markdown knowledge graph into Neo4j (optional backend for the MCP server).

    python mcp_server/migrate_kg.py --dry-run     # plan only: counts, dangling edges; no DB
    python mcp_server/migrate_kg.py               # incremental: upsert nodes, drop removed ones
    python mcp_server/migrate_kg.py --clean       # wipe the database first
    python mcp_server/migrate_kg.py --status      # JSON: node count, migrated_at, freshness

Neo4j is a disposable cache. Every run replaces each node's properties wholesale (`SET n =`)
and rebuilds all KG edges, so properties or links deleted from markdown disappear from the
graph too. Connection settings come from NEO4J_URI / NEO4J_USER / NEO4J_PASSWORD.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_server.kgstore import (  # noqa: E402
    DIR_TO_TYPE,
    RELATIONSHIPS,
    Edge,
    KGNode,
    default_kg_root,
    load_nodes,
    typed_edges,
)
from mcp_server.neo4j_store import SCHEMA_VERSION, Neo4jNotConfigured, get_driver  # noqa: E402

BATCH = 200


@dataclass
class Plan:
    nodes: list[KGNode]
    edges: list[Edge]
    dangling: list[Edge] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)

    def counts_by_type(self) -> dict[str, int]:
        return dict(sorted(Counter(n.type for n in self.nodes).items()))

    def counts_by_rel(self) -> dict[str, int]:
        return dict(sorted(Counter(e.rel for e in self.edges).items()))


def plan_migration(kg_root: Path) -> Plan:
    loaded = load_nodes(kg_root)
    nodes = sorted(loaded.nodes.values(), key=lambda n: n.id)
    edges, dangling = [], []
    for n in nodes:
        for e in typed_edges(n):
            (edges if e.dst in loaded.nodes else dangling).append(e)
    return Plan(nodes, edges, dangling, loaded.errors)


def label_for(node_type: str) -> str:
    """`sql-pattern` -> `SqlPattern`. Labels cannot be parameters, so they are sanitised here."""
    return "".join(part.capitalize() for part in re.split(r"[^a-z0-9]+", node_type.lower()) if part)


def node_props(n: KGNode) -> dict[str, str]:
    return {
        "id": n.id,
        "type": n.type,
        "title": n.title,
        "path": n.path,
        "body": n.body,
        "meta_json": json.dumps(n.meta, default=str, sort_keys=True),
    }


def _batches(items: list, size: int = BATCH):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def migrate(driver, plan: Plan, clean: bool = False, database: str | None = None) -> dict:
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    with driver.session(database=database) as s:
        s.run("CREATE CONSTRAINT kg_node_id IF NOT EXISTS FOR (n:KGNode) REQUIRE n.id IS UNIQUE")
        if clean:
            s.run("MATCH (n) DETACH DELETE n")
        for batch in _batches([node_props(n) for n in plan.nodes]):
            s.run("UNWIND $rows AS row MERGE (n:KGNode {id: row.id}) SET n = row", rows=batch)
        by_type: dict[str, list[str]] = defaultdict(list)
        for n in plan.nodes:
            by_type[n.type].append(n.id)
        all_labels = ":".join(
            label_for(t) for t in sorted(set(DIR_TO_TYPE.values()) | set(by_type))
        )
        s.run(f"MATCH (n:KGNode) REMOVE n:{all_labels}")
        for node_type, ids in by_type.items():
            s.run(f"MATCH (n:KGNode) WHERE n.id IN $ids SET n:{label_for(node_type)}", ids=ids)
        s.run(
            "MATCH (n:KGNode) WHERE NOT n.id IN $ids DETACH DELETE n",
            ids=[n.id for n in plan.nodes],
        )
        s.run("MATCH (:KGNode)-[r]->(:KGNode) DELETE r")
        by_rel: dict[str, list[dict]] = defaultdict(list)
        for e in plan.edges:
            by_rel[e.rel].append({"src": e.src, "dst": e.dst, "props": dict(e.props)})
        for rel, rows in by_rel.items():
            if rel not in RELATIONSHIPS:
                raise ValueError(f"unexpected relationship {rel!r}")
            for batch in _batches(rows):
                s.run(
                    "UNWIND $rows AS row MATCH (a:KGNode {id: row.src}) MATCH (b:KGNode {id: row.dst}) "
                    f"MERGE (a)-[r:{rel}]->(b) SET r += row.props",
                    rows=batch,
                )
        s.run(
            "MERGE (m:KgMeta {id: 'kg-meta'}) SET m.migrated_at = $t, m.node_count = $n, "
            "m.edge_count = $e, m.schema_version = $v",
            t=now,
            n=len(plan.nodes),
            e=len(plan.edges),
            v=SCHEMA_VERSION,
        )
    return {"migrated_at": now, "nodes": len(plan.nodes), "edges": len(plan.edges)}


def status(driver, kg_root: Path, database: str | None = None) -> dict:
    with driver.session(database=database) as s:
        rows = [
            dict(r)
            for r in s.run(
                "OPTIONAL MATCH (m:KgMeta {id: 'kg-meta'}) "
                "RETURN m.migrated_at AS migrated_at, m.node_count AS node_count, "
                "m.schema_version AS schema_version"
            )
        ]
    meta = rows[0] if rows else {}
    out = {k: meta.get(k) for k in ("migrated_at", "node_count", "schema_version")}
    try:
        from spa.kg.freshness import cache_status

        out["freshness"] = cache_status(meta.get("migrated_at"), kg_root)["status"]
    except ImportError:
        out["freshness"] = "unknown"
    if out.get("schema_version") not in (None, SCHEMA_VERSION):
        out["freshness"] = "stale"
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--clean", action="store_true", help="delete everything before loading")
    ap.add_argument("--dry-run", action="store_true", help="print the plan; do not connect")
    ap.add_argument("--status", action="store_true", help="print cache status as JSON")
    args = ap.parse_args(argv)
    kg_root = Path(args.kg_root or default_kg_root())

    if args.dry_run:
        plan = plan_migration(kg_root)
        print(
            json.dumps(
                {
                    "nodes": len(plan.nodes),
                    "edges": len(plan.edges),
                    "by_type": plan.counts_by_type(),
                    "by_relationship": plan.counts_by_rel(),
                    "dangling": [f"{e.src} -{e.rel}-> {e.dst}" for e in plan.dangling],
                    "parse_errors": plan.errors,
                },
                indent=1,
            )
        )
        return 0
    try:
        driver = get_driver()
    except Neo4jNotConfigured as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:
        if args.status:
            print(json.dumps(status(driver, kg_root)))
            return 0
        plan = plan_migration(kg_root)
        if plan.errors:
            for path, msg in plan.errors:
                print(f"warning: skipped {path}: {msg}", file=sys.stderr)
        print(json.dumps(migrate(driver, plan, clean=args.clean)))
        return 0
    finally:
        driver.close()


if __name__ == "__main__":
    raise SystemExit(main())
