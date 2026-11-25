"""Compatibility name for `spa.sql.executor` (the only path from the agent to the warehouse)."""

from spa.sql.executor import QueryResult, run_sql

__all__ = ["QueryResult", "run_sql"]
