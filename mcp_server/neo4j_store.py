"""Optional Neo4j backend: the same queries as the markdown store, served from a migrated graph.

Neo4j is a disposable cache built by `migrate_kg.py`; markdown stays the system of record.
Requires the `neo4j` driver (`pip install neo4j`) and NEO4J_URI / NEO4J_USER / NEO4J_PASSWORD.

Graph model (written by migrate_kg.py):
    (:KGNode {id, type, title, path, body, meta_json})   plus a label per type, e.g. :Metric
    (a:KGNode)-[:RELATED_TO|USES_TABLE|ON_TABLE|JOINS|QUERIES|COMPUTES|...]->(b:KGNode)
    (:KgMeta {id: 'kg-meta', migrated_at, node_count, edge_count, schema_version})
"""

from __future__ import annotations

import json
import os
import re
from itertools import islice
from typing import Any

from mcp_server.kgstore import BaseStore, Edge, KGNode, rank

SCHEMA_VERSION = 1
MAX_CYPHER_ROWS = 500
# A fast first pass only. The decision that counts is Neo4j's own plan (EXPLAIN must report
# query type "r"), the query runs in a read transaction, and the MCP server should connect as
# a user with only the built-in `reader` role (see mcp_server/README.md).
WRITE_CLAUSES = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|LOAD\s+CSV|IN\s+TRANSACTIONS"
    r"|SHOW|TERMINATE|GRANT|REVOKE|DENY|ALTER|RENAME|START|STOP|ENABLE|USE)\b",
    re.I,
)
# Procedures a read-only client may call. Anything else (apoc.*, dbms.*, most of db.*) is
# refused by its normalised name, so backticks, spacing and case do not hide it.
ALLOWED_PROCEDURES = {
    "db.labels",
    "db.relationshiptypes",
    "db.propertykeys",
    "db.schema.visualization",
    "db.schema.nodetypeproperties",
    "db.schema.reltypeproperties",
}
DENIED_NAMESPACES = ("apoc.", "dbms.", "gds.", "db.")
# One left-to-right pass, so a quote inside a comment (or `//` inside a string) cannot hide
# the text after it. Unterminated strings and comments run to the end of the query.
_LEXEMES = re.compile(
    r"(?P<str>'(?:[^'\\]|\\.)*(?:'|\Z)|\"(?:[^\"\\]|\\.)*(?:\"|\Z))"
    r"|(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))"
    r"|(?P<tick>`(?:[^`]|``)*(?:`|\Z))",
    re.S,
)
_QUALIFIED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_]*)+")
_CALL = re.compile(r"\bCALL\s+([A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_]*)*)", re.I)


class Neo4jNotConfigured(RuntimeError):
    pass


def neo4j_settings() -> dict[str, str]:
    missing = [k for k in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD") if not os.environ.get(k)]
    if missing:
        raise Neo4jNotConfigured(
            f"set {', '.join(missing)} (see .env.example) to use the Neo4j backend"
        )
    return {k: os.environ[k] for k in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD")}


def get_driver():
    """A neo4j driver from the environment. Raises if the driver or settings are missing."""
    try:
        from neo4j import GraphDatabase
    except ImportError as e:
        raise Neo4jNotConfigured("the Neo4j backend needs `pip install neo4j`") from e
    s = neo4j_settings()
    return GraphDatabase.driver(s["NEO4J_URI"], auth=(s["NEO4J_USER"], s["NEO4J_PASSWORD"]))


def _normalise(query: str) -> tuple[str, str]:
    """(keywords, names): comments and strings removed. In `keywords` backticked identifiers
    become `_` (a label called `CREATE` is not a clause); in `names` backticks are dropped so
    `apoc`.`create` reads as apoc.create."""
    keywords, names, pos = [], [], 0
    for m in _LEXEMES.finditer(query):
        keywords.append(query[pos : m.start()])
        names.append(query[pos : m.start()])
        if m.lastgroup == "str":
            keywords.append("''")
            names.append("''")
        elif m.lastgroup == "comment":
            keywords.append(" ")
            names.append(" ")
        else:
            keywords.append("_")
            names.append(m.group().strip("`").replace("``", "`"))
        pos = m.end()
    keywords.append(query[pos:])
    names.append(query[pos:])
    return "".join(keywords), "".join(names)


def _dotted(name: str) -> str:
    return re.sub(r"\s+", "", name).lower()


def cypher_rejection(query: str) -> str | None:
    """Why the static check refuses `query`, or None when it passes."""
    keywords, names = _normalise(query)
    if m := WRITE_CLAUSES.search(keywords):
        return f"clause {m.group(1).upper()} is not allowed"
    for m in _CALL.finditer(names):
        proc = _dotted(m.group(1))
        if proc not in ALLOWED_PROCEDURES:
            return f"procedure {proc} is not allowed"
    for m in _QUALIFIED.finditer(names):
        name = _dotted(m.group())
        if name.startswith(DENIED_NAMESPACES) and name not in ALLOWED_PROCEDURES:
            return f"{name} is not allowed"
    return None


def is_read_only_cypher(query: str) -> bool:
    """True when the static check finds no write clause, admin command or unlisted procedure."""
    return cypher_rejection(query) is None


def _node(record: dict[str, Any]) -> KGNode:
    meta = json.loads(record.get("meta_json") or "{}")
    return KGNode(
        id=record["id"],
        type=record.get("type", ""),
        title=record.get("title") or record["id"],
        path=record.get("path", ""),
        meta=meta,
        body=record.get("body", ""),
    )


class Neo4jStore(BaseStore):
    backend = "neo4j"

    def __init__(self, driver=None, database: str | None = None):
        self.driver = driver or get_driver()
        self.database = database or os.environ.get("NEO4J_DATABASE") or None

    def _run(self, query: str, **params: Any) -> list[dict[str, Any]]:
        with self.driver.session(database=self.database) as session:
            return [dict(r) for r in session.run(query, **params)]

    def close(self) -> None:
        self.driver.close()

    def get(self, node_id: str) -> KGNode | None:
        rows = self._run("MATCH (n:KGNode {id: $id}) RETURN properties(n) AS n", id=node_id)
        return _node(rows[0]["n"]) if rows else None

    def of_type(self, node_type: str) -> list[KGNode]:
        rows = self._run(
            "MATCH (n:KGNode {type: $t}) RETURN properties(n) AS n ORDER BY n.id", t=node_type
        )
        return [_node(r["n"]) for r in rows]

    def all_nodes(self) -> list[KGNode]:
        rows = self._run("MATCH (n:KGNode) RETURN properties(n) AS n ORDER BY n.id")
        return [_node(r["n"]) for r in rows]

    def edges_of(self, node_id: str) -> tuple[list[Edge], list[Edge]]:
        rows = self._run(
            "MATCH (a:KGNode {id: $id})-[r]-(b:KGNode) "
            "RETURN startNode(r).id AS src, endNode(r).id AS dst, type(r) AS rel, "
            "r.condition AS condition",
            id=node_id,
        )
        out, inc = [], []
        for r in rows:
            props = (("condition", r["condition"]),) if r.get("condition") else ()
            edge = Edge(r["src"], r["dst"], r["rel"], props)
            (out if r["src"] == node_id else inc).append(edge)
        return out, inc

    def search(self, query: str, node_type: str | None = None, limit: int = 10) -> list[dict]:
        # Narrow in the database, rank with the same scorer as the markdown store.
        terms = [t for t in re.split(r"\W+", query.lower()) if len(t) > 1] or [query.lower()]
        rows = self._run(
            "MATCH (n:KGNode) WHERE ($t IS NULL OR n.type = $t) AND any(term IN $terms WHERE "
            "toLower(n.id) CONTAINS term OR toLower(n.title) CONTAINS term "
            "OR toLower(n.meta_json) CONTAINS term OR toLower(n.body) CONTAINS term) "
            "RETURN properties(n) AS n",
            t=node_type,
            terms=terms,
        )
        return rank((_node(r["n"]) for r in rows), query, limit)

    def cypher(self, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if why := cypher_rejection(query):
            raise PermissionError(
                f"kg_cypher is read-only ({why}); stage changes with kg_stage_draft"
            )

        def work(tx):
            plan = tx.run(f"EXPLAIN {query}", **(params or {})).consume()
            kind = getattr(plan, "query_type", None)
            if kind != "r":
                raise PermissionError(
                    f"kg_cypher is read-only: Neo4j plans this query as type {kind!r}, not 'r'"
                )
            rows = tx.run(query, **(params or {}))
            bounded_rows = list(islice(rows, MAX_CYPHER_ROWS + 1))
            if len(bounded_rows) > MAX_CYPHER_ROWS:
                raise ValueError(
                    f"kg_cypher result exceeds the {MAX_CYPHER_ROWS}-row limit; "
                    "refine the query with LIMIT"
                )
            return [dict(row) for row in bounded_rows]

        with self.driver.session(database=self.database) as session:
            return session.execute_read(work)

    def migrated_at(self) -> str | None:
        rows = self._run("MATCH (m:KgMeta {id: 'kg-meta'}) RETURN m.migrated_at AS t")
        return rows[0]["t"] if rows else None
