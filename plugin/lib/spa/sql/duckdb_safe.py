"""The one way this package opens a DuckDB file for reading.

Every reader (the backend, freshness probes, the doctor, evals, the business review, the VOC
store) goes through `connect_readonly`, so the settings below hold everywhere: the database is
read-only, queries cannot touch other files or the network, extensions are never installed or
loaded on demand, and the configuration is locked so a query cannot switch any of it back on.
Writers (the demo data generators) open their own connections and never run agent SQL.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

SAFE_CONFIG: dict[str, object] = {
    "enable_external_access": False,
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
    "lock_configuration": True,
}


def connect_readonly(path: str | Path) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(path), read_only=True, config=dict(SAFE_CONFIG))
