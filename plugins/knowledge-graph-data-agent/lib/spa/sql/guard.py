"""Reject anything that is not exactly one read-only query.

The check walks the parsed syntax tree rather than matching keywords, so a column called
`update_date` or an alias `AS drop` is fine, while a write hidden in a CTE or a file-reading
table function is not.
"""

from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

from spa.errors import UnsafeSQLError

_ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
_WRITE_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Merge,
    exp.Command,
    exp.Into,
)
# Functions that read files, URLs or system state, or have side effects, across the dialects
# the backends target. Matched case-insensitively by name. This is defence in depth: the real
# control on any warehouse is a SELECT-only role (see docs/SECURITY.md).
_DENIED_FUNCTIONS = {
    # postgres
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "lo_import",
    "lo_export",
    "lo_creat",
    "lo_create",
    "lo_from_bytea",
    "lo_put",
    "lo_unlink",
    "lo_truncate",
    "lo_truncate64",
    "lowrite",
    "dblink",
    "dblink_exec",
    "set_config",
    "nextval",
    "setval",
    "pg_sleep",
    "pg_terminate_backend",
    "pg_cancel_backend",
    # spark / databricks
    "reflect",
    "java_method",
    "read_files",
    # snowflake / bigquery
    "system$get_privatelink_config",
    "external_query",
    # duckdb
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_ndjson",
    "read_text",
    "read_blob",
    "glob",
    "sniff_csv",
    "parquet_scan",
    "csv_scan",
    "json_scan",
    "load_extension",
    "getenv",
    "current_setting",
    "pragma",
    "query_table",
    "query",
    "read_json_objects",
    "read_json_objects_auto",
    "read_xlsx",
    "sqlite_scan",
    "delta_scan",
    "iceberg_scan",
    "parquet_metadata",
    "parquet_schema",
    "getvariable",
    "which_secret",
    # HTTP client extensions / remote SQL helpers
    "http_get",
    "http_head",
    "http_post",
    "http_put",
    "http_patch",
    "http_delete",
    "http_post_form",
    "http_post_multipart",
}
# Whole function families that read external data or state, or have side effects.
_DENIED_PREFIXES = ("read_", "duckdb_", "pragma_", "sqlite_", "postgres_", "mysql_", "iceberg_")
_DENIED_PREFIXES += ("delta_", "parquet_", "glob", "pg_advisory_", "pg_try_advisory_")
_DENIED_SUFFIXES = ("_scan", "_metadata", "_attach")

# The only functions allowed where a table goes (`FROM f(...)`). They generate rows and read
# nothing. Every other table-valued function is rejected, whatever its name.
ALLOWED_TABLE_FUNCTIONS = {
    "range",
    "generate_series",
    "generateseries",
    "explodinggenerateseries",  # SQLGlot's PostgreSQL AST key for generate_series.
    "exploding_generate_series",  # SQLGlot's PostgreSQL AST name for generate_series.
    "unnest",
    "explode",
}

# A plain identifier. Table names outside this (dots, slashes, spaces inside one quoted part)
# are how file paths and URLs end up in FROM, so they are refused.
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")


def is_identifier(name: object) -> bool:
    return isinstance(name, str) and IDENTIFIER_RE.fullmatch(name) is not None


def is_qualified_name(name: object, max_parts: int = 3) -> bool:
    """`table`, `schema.table` or `catalog.schema.table`, each part a plain identifier."""
    if not isinstance(name, str) or not name:
        return False
    parts = name.split(".")
    return len(parts) <= max_parts and all(is_identifier(p) for p in parts)


def quote_identifier(name: str) -> str:
    """Quote a dotted name part by part. Only for names that passed `is_qualified_name`."""
    if not is_qualified_name(name):
        raise UnsafeSQLError(f"{name!r} is not a plain table or column name.")
    return ".".join(f'"{p}"' for p in name.split("."))


def _denied_name(name: str) -> bool:
    return (
        name in _DENIED_FUNCTIONS
        or name.startswith(_DENIED_PREFIXES)
        or name.endswith(_DENIED_SUFFIXES)
    )


def _table_function_name(fn: exp.Expression) -> str:
    if isinstance(fn, exp.Anonymous):
        return str(fn.name).lower()
    try:
        return fn.sql_name().lower()
    except Exception:  # sql_name is undefined on a few internal nodes
        return fn.key.lower()


def _check_table_source(table: exp.Table, sql: str) -> None:
    source = table.this
    if isinstance(source, exp.Func):
        name = _table_function_name(source)
        if name not in ALLOWED_TABLE_FUNCTIONS:
            raise UnsafeSQLError(f"Table function {name} is not allowed in FROM.")
        return
    if isinstance(source, exp.Literal):
        raise UnsafeSQLError("Reading a file or URL as a table is not allowed.")
    for part in (table.args.get("catalog"), table.args.get("db"), source):
        if not isinstance(part, exp.Identifier):
            continue
        start = part.meta.get("start")
        if isinstance(start, int) and 0 <= start < len(sql) and sql[start] == "'":
            raise UnsafeSQLError("A string literal cannot be used as a table (file or URL read).")
        if not is_identifier(part.name):
            raise UnsafeSQLError(
                f"Table name {part.name!r} is not a plain identifier (file paths and URLs "
                "are not allowed as tables)."
            )


def _function_names(node: exp.Expression) -> set[str]:
    names = {type(node).__name__.lower()}
    if isinstance(node, exp.Anonymous):
        names.add(str(node.name).lower())
    else:
        try:
            names.add(node.sql_name().lower())
        except Exception:  # sql_name is undefined on a few internal nodes
            pass
    return names


def check_read_only(sql: str, dialect: str = "duckdb") -> exp.Expression:
    """Return the parsed query, or raise UnsafeSQLError explaining what is not allowed."""
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except sqlglot.errors.SqlglotError as e:  # parse and tokenizer errors alike
        # Parser exceptions may include snippets from the submitted SQL, which can
        # contain credentials or private literals. Keep diagnostics content-free.
        raise UnsafeSQLError(f"Could not parse SQL ({type(e).__name__}).") from None
    except RecursionError as e:
        raise UnsafeSQLError("SQL is nested too deeply to analyse.") from e
    if len(statements) != 1:
        raise UnsafeSQLError(f"Exactly one statement is allowed, got {len(statements)}.")
    tree = statements[0]
    if not isinstance(tree, _ALLOWED_ROOTS):
        raise UnsafeSQLError(f"Only SELECT queries are allowed, got {tree.key.upper()}.")
    if any(isinstance(n, exp.Lock) for n in tree.walk()):
        raise UnsafeSQLError("Locking reads (SELECT ... FOR UPDATE/SHARE) are not allowed.")
    for n in tree.walk():
        if type(n).__name__ in {"Summarize", "Describe", "Pivot", "Show"}:
            raise UnsafeSQLError(
                f"{type(n).__name__.upper()} is not supported; use a plain SELECT."
            )
        if isinstance(n, exp.Subquery) and not isinstance(n.this, (*_ALLOWED_ROOTS, exp.Values)):
            if isinstance(n.this, exp.Table):
                raise UnsafeSQLError("Parenthesised joins are not supported; flatten the join.")
            raise UnsafeSQLError(f"A subquery must be a SELECT, got {n.this.key.upper()}.")
    for node in tree.walk():
        if isinstance(node, _WRITE_NODES):
            raise UnsafeSQLError(f"Write operation {node.key.upper()} is not allowed.")
        if isinstance(node, exp.Table):
            _check_table_source(node, sql)
        if isinstance(node, exp.Func):
            denied = sorted(n for n in _function_names(node) if _denied_name(n))
            if denied:
                raise UnsafeSQLError(f"Function {denied[0]} is not allowed.")
    return tree


def check_filter_sql(predicate: str, dialect: str = "duckdb") -> exp.Expression:
    """Accept a single boolean predicate (a KG `mandatory_filters.sql`), nothing more.

    It must parse as the WHERE of a one-table SELECT, pass `check_read_only`, and contain no
    subquery, so it can only narrow the rows of the table it is written for.
    """
    tree = check_read_only(f"SELECT 1 FROM _filter_target WHERE {predicate}", dialect)
    if not isinstance(tree, exp.Select):
        raise UnsafeSQLError("A filter must be a single predicate, not a set operation.")
    extra = {k for k, v in tree.args.items() if v} - {"expressions", "from", "from_", "where"}
    if extra:
        raise UnsafeSQLError(f"A filter must be a single predicate; found {sorted(extra)}.")
    where = tree.args["where"]
    if any(isinstance(n, exp.Select | exp.Subquery) for n in where.walk()):
        raise UnsafeSQLError("A filter may not contain a subquery.")
    return where.this
