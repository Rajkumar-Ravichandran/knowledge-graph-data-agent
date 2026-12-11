"""Live warehouse schema, cached locally, and drift against what the knowledge graph documents.

The query contract checks SQL against the KG's documented columns. If the warehouse changes
(a column renamed, a new one added), the KG goes stale silently; `spa kg drift` compares the
two so the table node can be updated through the review flow.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pandas as pd

from spa.kg.loader import Graph
from spa.paths import cache_dir
from spa.sql.backends import Backend, get_backend
from spa.sql.cache import QueryCache
from spa.sql.guard import check_read_only

_IDENT = re.compile(r"^[A-Za-z_][\w.]*$")


class SchemaCache:
    def __init__(
        self, backend: Backend | None = None, root: Path | None = None, ttl_s: float = 24 * 3600
    ):
        if not math.isfinite(ttl_s) or ttl_s < 0:
            raise ValueError("ttl_s must be finite and non-negative")
        self.backend = backend or get_backend()
        self.root = Path(root or cache_dir() / "schemas")
        self.ttl_s = ttl_s
        self.cache = QueryCache(root=self.root, ttl_s=ttl_s)

    def _cache_namespace(self) -> str | None:
        token = getattr(self.backend, "cache_token", None)
        if not callable(token):
            return None
        try:
            identity = token()
        except Exception:
            return None
        if not isinstance(identity, str) or not identity.strip():
            return None
        return f"{self.backend.name}|{identity}"

    def columns(self, table: str, refresh: bool = False) -> list[str]:
        """Column names of `table` in the live warehouse (cached for `ttl_s`)."""
        if not _IDENT.match(table):
            raise ValueError(f"Not a table name: {table!r}")
        sql = f"SELECT * FROM {table} LIMIT 0"
        check_read_only(sql, self.backend.dialect)
        cache_namespace = self._cache_namespace()
        if not refresh and cache_namespace is not None:
            cached = self.cache.get(sql, cache_namespace)
            if cached is not None:
                return [str(column) for column in cached.columns]
        cols = [str(c) for c in self.backend.query(sql).columns]
        if cache_namespace is not None:
            self.cache.put(sql, cache_namespace, pd.DataFrame(columns=cols))
        return cols


def schema_drift(
    graph: Graph, cache: SchemaCache | None = None, refresh: bool = True
) -> dict[str, list[str]]:
    """Per table node: columns missing from the warehouse, and undocumented live columns."""
    cache = cache or SchemaCache()
    out: dict[str, list[str]] = {}
    for node in graph.of_type("table"):
        documented = {str(c).lower() for c in (node.get("columns") or {})}
        try:
            live = {c.lower() for c in cache.columns(str(node.get("full_name")), refresh)}
        except Exception as e:  # a missing table is drift too
            # Driver messages may include a DSN, access token, or other connection detail.
            out[node.id] = [f"cannot read from warehouse ({type(e).__name__})"]
            continue
        issues = [f"documented column `{c}` not in warehouse" for c in sorted(documented - live)]
        issues += [f"warehouse column `{c}` not documented" for c in sorted(live - documented)]
        out[node.id] = issues
    return out
