"""Live warehouse schema, cached locally, and drift against what the knowledge graph documents.

The query contract checks SQL against the KG's documented columns. If the warehouse changes
(a column renamed, a new one added), the KG goes stale silently; `spa kg drift` compares the
two so the table node can be updated through the review flow.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

from spa.kg.loader import Graph
from spa.paths import cache_dir
from spa.sql.backends import Backend, get_backend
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

    def _path(self, table: str) -> Path:
        return self.root / f"{self.backend.name}.{table.lower()}.json"

    def columns(self, table: str, refresh: bool = False) -> list[str]:
        """Column names of `table` in the live warehouse (cached for `ttl_s`)."""
        if not _IDENT.match(table):
            raise ValueError(f"Not a table name: {table!r}")
        path = self._path(table)
        if not refresh and path.exists() and time.time() - path.stat().st_mtime < self.ttl_s:
            return json.loads(path.read_text())
        sql = f"SELECT * FROM {table} LIMIT 0"
        check_read_only(sql, self.backend.dialect)
        cols = [str(c) for c in self.backend.query(sql).columns]
        self.root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cols))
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
