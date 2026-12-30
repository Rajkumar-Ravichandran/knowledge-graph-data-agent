"""Read access to the knowledge graph for the MCP tools.

`MarkdownStore` reads `knowledge_graph/` directly. It uses `spa.kg.loader` when the `spa`
package is importable and falls back to a small built-in parser otherwise, so the server can
run from a bare checkout. `Neo4jStore` (in `neo4j_store.py`) serves the same queries from a
migrated graph. Both inherit the query logic in `BaseStore`, which only needs `get`,
`of_type`, `all_nodes` and `edges_of`.

Edges are derived from frontmatter by `typed_edges`. The same function feeds the Neo4j
migration and `graph/build_graph.py`, so all three agree on what an edge is.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]

try:  # Prefer the package's taxonomy and loader so there is one definition of a node.
    from spa.kg import loader as _spa_loader
    from spa.kg.taxonomy import DIR_TO_TYPE, is_node_path, type_for_path
except ImportError:  # pragma: no cover - exercised only when spa is not installed
    _spa_loader = None
    DIR_TO_TYPE = {
        "metrics": "metric",
        "tables": "table",
        "segments": "segment",
        "dimensions": "dimension",
        "sql-patterns": "sql-pattern",
        "lexicon": "lexicon",
        "analysis-patterns": "analysis-pattern",
        "analytical": "analytical",
        "business-context": "business-context",
        "data-incidents": "data-incident",
        "findings": "finding",
    }

    def type_for_path(rel_path):  # type: ignore[no-redef]
        for part in Path(rel_path).parts[:-1]:
            if part in DIR_TO_TYPE:
                return DIR_TO_TYPE[part]
        return None

    def is_node_path(rel_path):  # type: ignore[no-redef]
        p = Path(rel_path)
        if p.suffix != ".md" or p.name in {"INDEX.md", "SCHEMA.md", "README.md", "SOURCES.md"}:
            return False
        return not any(part.startswith("_") for part in p.parts)


FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)

# Frontmatter list fields that point at other nodes, and the relationship each one creates.
LIST_EDGE_FIELDS: dict[str, str] = {
    "related": "RELATED_TO",
    "queries_tables": "QUERIES",
    "computes_metrics": "COMPUTES",
    "analyzes": "ANALYZES",
    "affects_metrics": "AFFECTS",
    "metrics": "ABOUT_METRIC",
    "segments": "ABOUT_SEGMENT",
}
TABLE_FIELD_REL = {"metric": "USES_TABLE", "segment": "ON_TABLE", "dimension": "ON_TABLE"}
RELATIONSHIPS = frozenset({*LIST_EDGE_FIELDS.values(), *TABLE_FIELD_REL.values(), "JOINS"})
EDGE_SOURCE_FIELDS = {
    **{relationship: field for field, relationship in LIST_EDGE_FIELDS.items()},
    **{relationship: "table" for relationship in TABLE_FIELD_REL.values()},
    "JOINS": "joins",
}


def default_kg_root() -> Path:
    return Path(os.environ.get("SPA_KG_ROOT", REPO_ROOT / "knowledge_graph"))


@dataclass
class KGNode:
    id: str
    type: str
    title: str
    path: str  # relative to the KG root
    meta: dict[str, Any]
    body: str

    def get(self, key: str, default: Any = None) -> Any:
        return self.meta.get(key, default)

    def list_field(self, key: str) -> list[str]:
        value = self.meta.get(key)
        return [str(v) for v in value] if isinstance(value, list) else []


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    rel: str
    props: tuple[tuple[str, str], ...] = ()


@dataclass
class LoadResult:
    nodes: dict[str, KGNode] = field(default_factory=dict)
    errors: list[tuple[str, str]] = field(default_factory=list)


def _parse(text: str) -> tuple[dict[str, Any], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError("missing YAML frontmatter")
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict):
        raise ValueError("frontmatter is not a mapping")
    return meta, m.group(2)


def load_nodes(root: Path) -> LoadResult:
    """Every node under `root`, keyed by id. Uses spa.kg.loader when available."""
    root = Path(root)
    result = LoadResult()
    if _spa_loader is not None:
        graph = _spa_loader.load_graph(root)
        for n in graph.nodes.values():
            rel = n.path.relative_to(root).as_posix()
            result.nodes[n.id] = KGNode(n.id, n.type, n.title, rel, dict(n.meta), n.body)
        result.errors = [(str(p), msg) for p, msg in graph.errors]
        return result
    for path in sorted(root.rglob("*.md")):  # pragma: no cover - fallback parser
        rel = path.relative_to(root).as_posix()
        if not is_node_path(rel):
            continue
        node_type = type_for_path(rel)
        try:
            meta, body = _parse(path.read_text(encoding="utf-8"))
        except (ValueError, yaml.YAMLError) as e:
            result.errors.append((rel, str(e)))
            continue
        if node_type is None:
            result.errors.append((rel, "not under a typed directory"))
            continue
        node_id = str(meta.get("id") or path.stem)
        if node_id in result.nodes:
            result.errors.append((rel, f"duplicate id {node_id!r}"))
            continue
        title = str(meta.get("title", node_id))
        result.nodes[node_id] = KGNode(node_id, node_type, title, rel, meta, body)
    return result


def typed_edges(node: KGNode) -> list[Edge]:
    """Edges implied by one node's frontmatter. Targets are not checked here."""
    out: list[Edge] = []
    for key, rel in LIST_EDGE_FIELDS.items():
        for target in node.list_field(key):
            out.append(Edge(node.id, target, rel))
    if node.type in TABLE_FIELD_REL and node.get("table"):
        out.append(Edge(node.id, str(node.get("table")), TABLE_FIELD_REL[node.type]))
    if node.type == "table":
        for j in node.get("joins") or []:
            if isinstance(j, dict) and j.get("table"):
                cond = str(j.get("condition", ""))
                out.append(Edge(node.id, str(j["table"]), "JOINS", (("condition", cond),)))
    return list(dict.fromkeys(out))


def section(body: str, heading: str) -> str:
    """Text under `## heading` up to the next level-2 heading (case-insensitive)."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", body, re.M | re.S | re.I)
    return m.group(1).strip() if m else ""


def bullets(text: str) -> list[str]:
    items: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("- ", "* ")):
            items.append(stripped[2:].strip())
        elif items and stripped and line.startswith((" ", "\t")):
            items[-1] += " " + stripped
    return items


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9_]+", text.lower()) if len(t) > 1]


def _names(node: KGNode) -> list[str]:
    names = [node.id, node.title, *node.list_field("aliases")]
    if node.get("term"):
        names.append(str(node.get("term")))
    return [n.lower() for n in names]


def score_node(node: KGNode, query: str) -> float:
    q = query.lower().strip()
    if not q:
        return 0.0
    names = _names(node)
    score = 0.0
    if q == node.id.lower():
        score += 100
    elif q in names:
        score += 80
    elif any(q in n for n in names):
        score += 40
    body = node.body.lower()
    for tok in _tokens(q):
        if any(tok in n for n in names):
            score += 10
        score += min(body.count(tok), 5)
    return score


def snippet(body: str, query: str, width: int = 160) -> str:
    text = " ".join(body.split())
    for tok in _tokens(query) or [""]:
        i = text.lower().find(tok)
        if i >= 0:
            start = max(0, i - width // 3)
            return ("..." if start else "") + text[start : start + width]
    return text[:width]


def rank(pool: Iterable[KGNode], query: str, limit: int = 10) -> list[dict]:
    scored = [(score_node(n, query), n) for n in pool]
    scored = [(s, n) for s, n in scored if s > 0]
    scored.sort(key=lambda sn: (-sn[0], sn[1].id))
    return [
        {
            "id": n.id,
            "type": n.type,
            "title": n.title,
            "score": round(s, 1),
            "snippet": snippet(n.body, query),
        }
        for s, n in scored[: max(1, int(limit))]
    ]


class BaseStore:
    """Query logic shared by every backend."""

    backend = "base"

    # Backends implement these four.
    def get(self, node_id: str) -> KGNode | None:
        raise NotImplementedError

    def of_type(self, node_type: str) -> list[KGNode]:
        raise NotImplementedError

    def all_nodes(self) -> list[KGNode]:
        raise NotImplementedError

    def edges_of(self, node_id: str) -> tuple[list[Edge], list[Edge]]:
        """(outgoing, incoming) edges whose both ends exist."""
        raise NotImplementedError

    # ------------------------------------------------------------------ resolution

    def resolve(self, term: str, node_type: str | None = None) -> KGNode | None:
        """Exact id, then exact alias/title/term match (case-insensitive)."""
        node = self.get(term)
        if node and (node_type is None or node.type == node_type):
            return node
        t = term.lower().strip()
        candidates = self.of_type(node_type) if node_type else self.all_nodes()
        for n in candidates:
            if t in _names(n):
                return n
        return None

    def require(self, term: str, node_type: str | None = None) -> KGNode:
        node = self.resolve(term, node_type)
        if node is None:
            kind = f" {node_type}" if node_type else ""
            raise KeyError(f"no{kind} node matches {term!r}; try kg_search")
        return node

    # ------------------------------------------------------------------ tools

    def search(self, query: str, node_type: str | None = None, limit: int = 10) -> list[dict]:
        pool = self.of_type(node_type) if node_type else self.all_nodes()
        return rank(pool, query, limit)

    def get_node(self, term: str, full: bool = False, excerpt: int = 600) -> dict:
        node = self.require(term)
        body = node.body.strip()
        out_edges, in_edges = self.edges_of(node.id)
        return {
            "id": node.id,
            "type": node.type,
            "title": node.title,
            "path": node.path,
            "meta": node.meta,
            "body": body if full or len(body) <= excerpt else body[:excerpt] + " ...",
            "truncated": not full and len(body) > excerpt,
            "outgoing": [{"rel": e.rel, "to": e.dst, **dict(e.props)} for e in out_edges],
            "incoming": [{"rel": e.rel, "from": e.src} for e in in_edges],
        }

    def neighbors(self, term: str, depth: int = 1, relationship: str | None = None) -> list[dict]:
        depth = max(1, min(int(depth), 3))
        start = self.require(term)
        seen = {start.id: 0}
        via: dict[str, str] = {}
        queue = deque([start.id])
        while queue:
            current = queue.popleft()
            if seen[current] >= depth:
                continue
            out_edges, in_edges = self.edges_of(current)
            for e, other in [(e, e.dst) for e in out_edges] + [(e, e.src) for e in in_edges]:
                if relationship and e.rel != relationship:
                    continue
                if other not in seen:
                    seen[other] = seen[current] + 1
                    via[other] = e.rel
                    queue.append(other)
        out = []
        for node_id, dist in sorted(seen.items(), key=lambda kv: (kv[1], kv[0])):
            if node_id == start.id:
                continue
            n = self.get(node_id)
            if n:
                out.append(
                    {
                        "id": n.id,
                        "type": n.type,
                        "title": n.title,
                        "distance": dist,
                        "via": via[n.id],
                    }
                )
        return out

    def explain_path(self, source: str, target: str, max_depth: int = 6) -> dict:
        """Return one deterministic shortest path through declared KG relationships.

        A path explains the graph's documented links. It does not establish that a warehouse
        query follows those links or that a physical data dependency exists.
        """
        if isinstance(max_depth, bool) or not isinstance(max_depth, int) or not 1 <= max_depth <= 8:
            raise ValueError("max_depth must be an integer from 1 to 8")
        start = self.require(source)
        end = self.require(target)

        def node_ref(node: KGNode) -> dict[str, str]:
            return {"id": node.id, "type": node.type, "title": node.title, "path": node.path}

        if start.id == end.id:
            return {
                "found": True,
                "source": node_ref(start),
                "target": node_ref(end),
                "nodes": [node_ref(start)],
                "hops": [],
                "hop_count": 0,
                "max_depth": max_depth,
                "claim_limit": (
                    "Edges are declared in knowledge-graph frontmatter. A path does not prove "
                    "runtime warehouse lineage or query execution."
                ),
            }

        depth = {start.id: 0}
        parent: dict[str, tuple[str, Edge, str]] = {}
        queue = deque([start.id])
        while queue and end.id not in depth:
            current = queue.popleft()
            if depth[current] >= max_depth:
                continue
            outgoing, incoming = self.edges_of(current)
            choices = [(edge, edge.dst, "declared") for edge in outgoing] + [
                (edge, edge.src, "reverse") for edge in incoming
            ]
            choices.sort(
                key=lambda item: (
                    item[0].rel == "RELATED_TO",
                    item[0].rel,
                    item[1],
                    item[2],
                    item[0].props,
                )
            )
            for edge, neighbor, traversal in choices:
                if neighbor in depth:
                    continue
                depth[neighbor] = depth[current] + 1
                parent[neighbor] = (current, edge, traversal)
                queue.append(neighbor)
                if neighbor == end.id:
                    break

        if end.id not in depth:
            return {
                "found": False,
                "source": node_ref(start),
                "target": node_ref(end),
                "max_depth": max_depth,
                "claim_limit": (
                    "No documented graph path was found within this depth. This does not prove "
                    "that no real-world dependency exists."
                ),
            }

        route: list[tuple[str, str, Edge, str]] = []
        cursor = end.id
        while cursor != start.id:
            previous, edge, traversal = parent[cursor]
            route.append((previous, cursor, edge, traversal))
            cursor = previous
        route.reverse()

        nodes = [node_ref(start)]
        hops = []
        for from_id, to_id, edge, traversal in route:
            declaring_node = self.get(edge.src)
            node = self.get(to_id)
            if declaring_node is None or node is None:
                raise ValueError("graph changed while the path was being explained")
            hops.append(
                {
                    "from": from_id,
                    "to": to_id,
                    "relationship": edge.rel,
                    "traversal": traversal,
                    "declared_by": declaring_node.path,
                    "frontmatter_field": EDGE_SOURCE_FIELDS.get(edge.rel, "unknown"),
                    **dict(edge.props),
                }
            )
            nodes.append(node_ref(node))

        return {
            "found": True,
            "source": node_ref(start),
            "target": node_ref(end),
            "nodes": nodes,
            "hops": hops,
            "hop_count": len(hops),
            "max_depth": max_depth,
            "claim_limit": (
                "Edges are declared in knowledge-graph frontmatter. A path does not prove "
                "runtime warehouse lineage or query execution."
            ),
        }

    def list_by_type(self, node_type: str) -> list[dict]:
        if node_type not in set(DIR_TO_TYPE.values()):
            raise KeyError(
                f"unknown node type {node_type!r}; one of {sorted(set(DIR_TO_TYPE.values()))}"
            )
        return [{"id": n.id, "title": n.title, "path": n.path} for n in self.of_type(node_type)]

    def stats(self) -> dict:
        by_type: dict[str, int] = defaultdict(int)
        by_rel: dict[str, int] = defaultdict(int)
        for n in self.all_nodes():
            by_type[n.type] += 1
            for e in self.edges_of(n.id)[0]:
                by_rel[e.rel] += 1
        return {
            "backend": self.backend,
            "nodes": sum(by_type.values()),
            "by_type": dict(sorted(by_type.items())),
            "edges": sum(by_rel.values()),
            "by_relationship": dict(sorted(by_rel.items())),
        }

    def metric_context(self, term: str) -> dict:
        """Everything needed to compute a metric correctly, in one response."""
        metric = self.require(term, "metric")
        table = self.get(str(metric.get("table", "")))
        joinable = {table.id} if table else set()
        if table:
            for j in table.get("joins") or []:
                if isinstance(j, dict) and j.get("table"):
                    joinable.add(str(j["table"]))

        def on_reachable_table(n: KGNode) -> bool:
            return str(n.get("table", "")) in joinable

        quirks = [f"[{metric.id}] {b}" for b in bullets(section(metric.body, "Caveats"))]
        table_info = None
        filters: list[str] = []
        if table:
            filters = [
                str(f.get("sql"))
                for f in table.get("mandatory_filters") or []
                if isinstance(f, dict) and f.get("sql")
            ]
            quirks += [f"[{table.id}] {b}" for b in bullets(section(table.body, "Caveats"))]
            table_info = {
                "id": table.id,
                "full_name": table.get("full_name"),
                "alias": table.get("alias"),
                "grain": table.get("grain"),
                "date_column": table.get("date_column"),
                "refresh": table.get("refresh"),
                "mandatory_filters": table.get("mandatory_filters") or [],
                "known_literals": table.get("known_literals") or {},
                "joins": table.get("joins") or [],
            }

        incidents = []
        for inc in self.of_type("data-incident"):
            if metric.id in inc.list_field("affects_metrics"):
                incidents.append(
                    {
                        "id": inc.id,
                        "title": inc.title,
                        "status": inc.get("status"),
                        "start": str(inc.get("start")),
                        "end": str(inc.get("end")),
                        "workaround": section(inc.body, "Workaround"),
                    }
                )
                if inc.get("status") != "resolved":
                    quirks.append(f"[{inc.id}] open data incident: {inc.title}")

        return {
            "metric": {
                "id": metric.id,
                "title": metric.title,
                "aliases": metric.list_field("aliases"),
                "formula": {
                    "numerator": metric.get("numerator"),
                    "denominator": metric.get("denominator"),
                    "volume": metric.get("volume"),
                },
                "unit": metric.get("unit"),
                "direction": metric.get("direction"),
                "valid_range": metric.get("valid_range"),
                "typical_range": metric.get("typical_range"),
                "min_volume": metric.get("min_volume"),
                "date_column": metric.get("date_column"),
                "definition": section(metric.body, "Definition"),
            },
            "table": table_info,
            "sql_template": _sql_template(metric, table, filters),
            "segments": [
                {"id": s.id, "title": s.title, "table": s.get("table"), "filter": s.get("filter")}
                for s in self.of_type("segment")
                if on_reachable_table(s)
            ],
            "dimensions": [
                {
                    "id": d.id,
                    "table": d.get("table"),
                    "column": d.get("column"),
                    "values": d.get("values"),
                }
                for d in self.of_type("dimension")
                if on_reachable_table(d)
            ],
            "sql_patterns": [
                {"id": p.id, "title": p.title}
                for p in self.of_type("sql-pattern")
                if metric.id in p.list_field("computes_metrics")
            ],
            "incidents": incidents,
            "findings": [
                {
                    "id": f.id,
                    "title": f.title,
                    "date": str(f.get("date")),
                    "status": f.get("status"),
                }
                for f in self.of_type("finding")
                if metric.id in f.list_field("metrics") and f.get("status") == "active"
            ],
            "quirks": quirks,
            "related": metric.list_field("related"),
        }


def _declares_date_column(table: KGNode, date_column: object) -> bool:
    if not isinstance(date_column, str) or not date_column:
        return False
    parts = date_column.split(".")
    if len(parts) > 2 or any(not part for part in parts):
        return False
    if any(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", part) is None for part in parts):
        return False
    if len(parts) == 2 and parts[0] != table.get("alias"):
        return False
    columns = table.get("columns")
    if isinstance(columns, dict):
        return parts[-1] in columns
    return isinstance(columns, list) and parts[-1] in columns


def _sql_template(metric: KGNode, table: KGNode | None, filters: list[str]) -> str | None:
    if table is None:
        return None
    num, den = metric.get("numerator"), metric.get("denominator")
    value = f"({num}) * 1.0 / NULLIF({den}, 0)" if den else str(num)
    date_col = metric.get("date_column") or table.get("date_column")
    if not _declares_date_column(table, date_col):
        return None
    where = [*filters, f"{date_col} BETWEEN :start_date AND :end_date"]
    return (
        f"SELECT {value} AS {metric.id}\n"
        f"FROM {table.get('full_name')} {table.get('alias', '')}".rstrip()
        + "\nWHERE "
        + "\n  AND ".join(where)
    )


class MarkdownStore(BaseStore):
    """Serves the markdown KG, reloading automatically when a node file changes."""

    backend = "markdown"

    def __init__(self, root: Path | None = None):
        self.root = Path(root or default_kg_root())
        self._stamp: tuple[int, float] | None = None
        self._load()

    def _fingerprint(self) -> tuple[int, float]:
        files = [
            p for p in self.root.rglob("*.md") if is_node_path(p.relative_to(self.root).as_posix())
        ]
        return len(files), max((p.stat().st_mtime for p in files), default=0.0)

    def _load(self) -> None:
        result = load_nodes(self.root)
        self.nodes = result.nodes
        self.errors = result.errors
        self._out: dict[str, list[Edge]] = defaultdict(list)
        self._in: dict[str, list[Edge]] = defaultdict(list)
        self.dangling: list[Edge] = []
        for n in self.nodes.values():
            for e in typed_edges(n):
                if e.dst in self.nodes:
                    self._out[e.src].append(e)
                    self._in[e.dst].append(e)
                else:
                    self.dangling.append(e)
        self._stamp = self._fingerprint()

    def refresh(self) -> bool:
        """Reload if any node file was added, removed or modified. Returns True on reload."""
        if self._fingerprint() != self._stamp:
            self._load()
            return True
        return False

    def get(self, node_id: str) -> KGNode | None:
        return self.nodes.get(node_id)

    def of_type(self, node_type: str) -> list[KGNode]:
        return sorted((n for n in self.nodes.values() if n.type == node_type), key=lambda n: n.id)

    def all_nodes(self) -> list[KGNode]:
        return sorted(self.nodes.values(), key=lambda n: n.id)

    def edges_of(self, node_id: str) -> tuple[list[Edge], list[Edge]]:
        return list(self._out.get(node_id, [])), list(self._in.get(node_id, []))

    def all_edges(self) -> list[Edge]:
        return [e for edges in self._out.values() for e in edges]
