"""The only path from the agent to the warehouse: guard, then contract, then cache or backend."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field

import pandas as pd

from spa.errors import ContractViolation, QueryResultTooLarge
from spa.kg.loader import Graph, load_graph
from spa.retry import with_retry
from spa.sql.backends import (
    MAX_RESULT_BYTES,
    MAX_RESULT_ROWS,
    Backend,
    get_backend,
    result_size_bytes,
)
from spa.sql.cache import QueryCache
from spa.sql.contract import check_contract
from spa.tracing import span


@dataclass
class QueryResult:
    sql: str
    df: pd.DataFrame
    warnings: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    cached: bool = False
    elapsed_s: float = 0.0


def run_sql(
    sql: str,
    graph: Graph | None = None,
    backend: Backend | None = None,
    cache: QueryCache | None = None,
    use_cache: bool = True,
    allow_unknown_tables: bool = False,
    case_sensitive_quoted_identifiers: bool = False,
) -> QueryResult:
    """Execute one read-only query that satisfies the KG query contract.

    Raises UnsafeSQLError for anything but a single SELECT, ContractViolation when a KG rule is
    broken (for example a missing mandatory filter).
    """
    graph = graph or load_graph()
    backend = backend or get_backend()
    sql_fingerprint = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    with span("run_sql", backend=backend.name, sql_sha256=sql_fingerprint) as rec:
        contract = check_contract(
            sql,
            graph,
            backend.dialect,
            allow_unknown_tables,
            case_sensitive_quoted_identifiers,
        )
        rec["contract_errors"] = len(contract.errors)
        if not contract.ok:
            raise ContractViolation(contract.errors)
        cache = cache or QueryCache()
        token = getattr(backend, "cache_token", None)
        cache_ns = None
        if use_cache and callable(token):
            try:
                identity = token()
                if isinstance(identity, str) and identity.strip():
                    # The same SQL text can have different meanings across dialects (for
                    # example, integer division). Keep those result-cache namespaces apart.
                    cache_ns = f"{backend.name}|{backend.dialect}|{identity}"
            except Exception:
                # Caching is optional; a broken identity hook must not block a valid query.
                pass
        cache_enabled = use_cache and cache_ns is not None
        if use_cache and cache_ns is None:
            rec["cache_bypassed"] = "backend identity unavailable"
        t0 = time.perf_counter()
        if cache_enabled and (hit := cache.get(sql, cache_ns)) is not None:
            if len(hit) > MAX_RESULT_ROWS:
                raise QueryResultTooLarge(
                    f"Cached query result exceeds the {MAX_RESULT_ROWS:,}-row limit. "
                    "Filter or aggregate the query before retrying."
                )
            if result_size_bytes(hit) > MAX_RESULT_BYTES:
                raise QueryResultTooLarge(
                    f"Cached query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                    "Filter or aggregate the query, or shorten large text columns."
                )
            rec.update(cached=True, rows=len(hit))
            return QueryResult(sql, hit, contract.warnings, contract.tables, True, 0.0)
        df = with_retry()(backend.query)(sql)
        if len(df) > MAX_RESULT_ROWS:
            raise QueryResultTooLarge(
                f"Query result exceeds the {MAX_RESULT_ROWS:,}-row limit. "
                "Filter or aggregate the query before retrying."
            )
        if result_size_bytes(df) > MAX_RESULT_BYTES:
            raise QueryResultTooLarge(
                f"Query result exceeds the {MAX_RESULT_BYTES:,}-byte limit. "
                "Filter or aggregate the query, or shorten large text columns."
            )
        if cache_enabled:
            cache.put(sql, cache_ns, df)
        rec.update(cached=False, rows=len(df))
        return QueryResult(
            sql, df, contract.warnings, contract.tables, False, round(time.perf_counter() - t0, 3)
        )
