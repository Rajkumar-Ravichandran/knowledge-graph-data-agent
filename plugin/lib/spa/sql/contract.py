"""Query contract: rules from the knowledge graph that every query must satisfy.

Errors block execution; warnings are returned with the result so the agent can surface them.

Checked per SELECT scope (every subquery, CTE body and UNION branch is its own scope):

- Every table source must be documented in the KG, and a CTE may not reuse a documented
  table's name. Table functions in FROM are rejected unless allow-listed (`range`, ...).
- Every documented `mandatory_filters` predicate must hold for every place a table is read:
  it must be a top-level AND conjunct of that scope's WHERE, or of a join's ON where the join
  removes the rows (an inner join; the joined table of a LEFT join; the earlier tables of a
  RIGHT join), written against the alias the table has in that scope. Equivalent boolean
  forms count (`= FALSE`, `IS FALSE`, `NOT x`, `<> TRUE`). A filter under OR or NOT, with the
  wrong value, in another scope, or on the preserved side of an outer join does not count.
- Fail closed: every table in the query must be read by a SELECT scope the checker can see
  (so constructs it cannot analyse are rejected), and a documented table's alias may not
  rename its columns.
- String literals compared with a column that has `known_literals` must be a known value
  (warning, with a case-insensitive suggestion).
- A column qualified with a documented table's alias (`c.chanel`) must be one of that table's
  documented columns (warning, with a spelling suggestion).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, traverse_scope

from spa.kg.loader import Graph, Node
from spa.sql.guard import ALLOWED_TABLE_FUNCTIONS, check_read_only

__all__ = ["ALLOWED_TABLE_FUNCTIONS", "ContractResult", "check_contract", "table_index"]

_ASCII_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _fold(name: object) -> str:
    """Fold identifier case the way DuckDB does: ASCII letters only. Python's str.lower() also
    folds other alphabets, which would make `"Ж"` and `"ж"` (two aliases to DuckDB) look equal."""
    return str(name).translate(_ASCII_FOLD)


@dataclass
class ContractResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def table_index(graph: Graph) -> dict[str, Node]:
    out: dict[str, Node] = {}
    for node in graph.of_type("table"):
        out[_fold(node.get("full_name", node.id))] = node
    return out


def _qualified(table: exp.Table) -> str:
    parts = [p for p in (table.catalog, table.db, table.name) if p]
    return _fold(".".join(parts))


def _lookup(index: dict[str, Node], table: exp.Table) -> Node | None:
    node = index.get(_qualified(table))
    if node is None and table.db and _fold(table.db) == "main":
        node = index.get(_fold(table.name))  # DuckDB's default schema
    return node


def _conjuncts(condition: exp.Expression | None) -> list[exp.Expression]:
    if condition is None:
        return []
    while isinstance(condition, exp.Paren):
        condition = condition.this
    if isinstance(condition, exp.And):
        return _conjuncts(condition.left) + _conjuncts(condition.right)
    return [condition]


def _strip_bool_literal_cast(e: exp.Expression) -> exp.Expression:
    """`CAST(FALSE AS BOOLEAN)` -> `FALSE`. Only a plain CAST of a boolean literal to BOOLEAN:
    TRY_CAST (a Cast subclass) and casts on the column side change meaning and are kept."""
    while isinstance(e, exp.Paren):
        e = e.this
    if type(e) is exp.Cast and e.to.is_type("boolean") and isinstance(e.this, exp.Boolean):
        return e.this
    return e


def _bool_normal(e: exp.Expression) -> exp.Expression:
    """Rewrite `NOT x`, `x IS FALSE`, `x <> TRUE`, `x IN (FALSE)`, `x IS NOT DISTINCT FROM
    FALSE` (and the TRUE-valued mirrors) as `x = <bool>`."""
    while isinstance(e, exp.Paren):
        e = e.this
    if isinstance(e, exp.Not) and isinstance(e.this, exp.Column):
        return exp.EQ(this=e.this, expression=exp.Boolean(this=False))
    if isinstance(e, exp.Column):
        return exp.EQ(this=e, expression=exp.Boolean(this=True))
    if isinstance(e, exp.In) and len(e.expressions) == 1 and not e.args.get("query"):
        e = exp.EQ(this=e.this, expression=e.expressions[0])
    if isinstance(e, exp.NullSafeEQ):
        e = exp.Is(this=e.this, expression=e.expression)
    if isinstance(e, exp.Is | exp.EQ | exp.NEQ):
        left, right = _strip_bool_literal_cast(e.this), _strip_bool_literal_cast(e.expression)
        if isinstance(left, exp.Boolean) and not isinstance(right, exp.Boolean):
            left, right = right, left
        if isinstance(right, exp.Boolean) and isinstance(left, exp.Column):
            value = right.this if not isinstance(e, exp.NEQ) else not right.this
            return exp.EQ(this=left, expression=exp.Boolean(this=value))
        return type(e)(this=left, expression=right)
    return e


def _canonical(e: exp.Expression, alias: str, qualify: set[str], dialect: str) -> set[str]:
    """Normalised SQL of a predicate and its commuted form. Identifiers are lowercased and
    unquoted (string literals keep their case); unqualified columns named in `qualify` are
    qualified with `alias`."""
    e = _bool_normal(e.copy())
    for col in e.find_all(exp.Column):
        if not col.table and _fold(col.name) in qualify:
            col.set("table", exp.to_identifier(alias))
    for ident in e.find_all(exp.Identifier):
        name = _fold(str(ident.this))
        ident.set("this", name)
        # Unquote only plain names: `"c.is_test"` (one identifier containing a dot) must never
        # render like `c.is_test` (column is_test of alias c).
        ident.set("quoted", not re.fullmatch(r"[a-z_][a-z0-9_$]*", name))
    forms = {e.sql(dialect=dialect, comments=False)}
    if isinstance(e, exp.EQ | exp.NEQ):
        swapped = type(e)(this=e.expression.copy(), expression=e.this.copy())
        forms.add(swapped.sql(dialect=dialect, comments=False))
    return forms


def _required(f: dict, canonical_alias: str, alias: str, dialect: str) -> tuple[set[str], str]:
    """Normalised forms of a mandatory predicate rewritten onto `alias`, and a display form."""
    pred = sqlglot.parse_one(str(f["sql"]), read=dialect)
    for col in pred.find_all(exp.Column):
        if not col.table or _fold(col.table) == _fold(canonical_alias):
            col.set("table", exp.to_identifier(alias))
    return _canonical(pred, _fold(alias), set(), dialect), pred.sql(dialect=dialect)


def _scope_predicates(scope: Scope, alias: str, qualify: set[str], dialect: str) -> set[str]:
    """Normalised predicates that remove every unwanted row read from `alias` in this scope."""
    select = scope.expression
    where = select.args.get("where")
    preds = _conjuncts(where.this if where else None)
    from_ = select.args.get("from_") or select.args.get("from")
    seen = [_fold(from_.this.alias_or_name)] if from_ is not None and from_.this else []
    target = _fold(alias)
    for join in select.args.get("joins") or []:
        joined = _fold(join.this.alias_or_name) if join.this is not None else ""
        side = (join.side or "").upper()
        kind = (join.kind or "").upper()
        method = (join.args.get("method") or "").upper()
        if not (side or kind or method or join.args.get("on") or join.args.get("using")):
            # A comma binds more loosely than JOIN: `a, b RIGHT JOIN c ON ...` is
            # `a CROSS JOIN (b RIGHT JOIN c ON ...)`, so later ONs never reach earlier groups.
            seen = [joined]
            continue
        if kind == "ANTI":  # keeps the earlier rows that fail ON: it filters only the joined table
            applies = target == joined
        elif kind == "SEMI":  # keeps the earlier rows that pass ON
            applies = target in seen or target == joined
        elif method or kind not in {"", "INNER", "CROSS", "OUTER"}:
            applies = False  # ASOF, POSITIONAL and other special joins: never trust their ON
        elif not side:  # inner (or comma/cross with ON): restricts every table joined so far
            applies = target in seen or target == joined
        elif side == "LEFT":  # rows of the joined table that fail ON are dropped
            applies = target == joined
        elif side == "RIGHT":  # rows of the earlier tables that fail ON are dropped
            applies = target in seen
        else:  # FULL: nothing is dropped
            applies = False
        if applies:
            preds += _conjuncts(join.args.get("on"))
        seen.append(joined)
    out: set[str] = set()
    for p in preds:
        out |= _canonical(p, _fold(alias), qualify, dialect)
    return out


def _unique_columns(scope: Scope, alias: str, index: dict[str, Node]) -> set[str]:
    """Columns that, written unqualified in this scope, can only mean `alias`'s table."""

    def cols(src: exp.Expression) -> set[str]:
        node = _lookup(index, src) if isinstance(src, exp.Table) else None
        return {_fold(str(c)) for c in (node.get("columns") or {})} if node else set()

    mine = cols(scope.sources[alias])
    others: set[str] = set()
    for name, src in scope.sources.items():
        if name != alias:
            others |= cols(src) if isinstance(src, exp.Table) else {"*"}
    if "*" in others:  # a derived table or CTE could define any column name
        return set() if len(scope.sources) > 1 else mine
    return mine - others


def _literal_checks(tree: exp.Expression, literals: dict[str, list[str]]) -> list[str]:
    warnings = []
    pairs: list[tuple[exp.Column, exp.Literal]] = []
    for cmp in tree.find_all(exp.EQ, exp.NEQ):
        left, right = cmp.left, cmp.right
        if isinstance(left, exp.Column) and isinstance(right, exp.Literal) and right.is_string:
            pairs.append((left, right))
        elif isinstance(right, exp.Column) and isinstance(left, exp.Literal) and left.is_string:
            pairs.append((right, left))
    for in_ in tree.find_all(exp.In):
        if isinstance(in_.this, exp.Column):
            for v in in_.expressions:
                if isinstance(v, exp.Literal) and v.is_string:
                    pairs.append((in_.this, v))
    for col, lit in pairs:
        allowed = literals.get(_fold(col.name))
        if not allowed or lit.this in allowed:
            continue
        match = next((a for a in allowed if _fold(a) == _fold(lit.this)), None)
        hint = f" Did you mean '{match}'?" if match else f" Known values: {', '.join(allowed)}."
        warnings.append(f"'{lit.this}' is not a known value of {col.name}.{hint}")
    return warnings


def _column_checks(scopes: list[Scope], index: dict[str, Node]) -> list[str]:
    warnings, seen = [], set()
    for scope in scopes:
        aliases = {
            _fold(name): node
            for name, src in scope.sources.items()
            if isinstance(src, exp.Table) and (node := _lookup(index, src)) is not None
        }
        for col in scope.columns:
            qualifier = _fold(col.table) if col.table else ""
            node = aliases.get(qualifier)
            if node is None or not col.name or (qualifier, _fold(col.name)) in seen:
                continue
            seen.add((qualifier, _fold(col.name)))
            documented = [str(c) for c in node.get("columns") or {}]
            if documented and _fold(col.name) not in {_fold(c) for c in documented}:
                close = difflib.get_close_matches(_fold(col.name), documented, n=1)
                hint = f" Did you mean `{qualifier}.{close[0]}`?" if close else ""
                warnings.append(
                    f"Column `{qualifier}.{col.name}` is not documented on {node.id}.{hint}"
                )
    return warnings


def _function_name(source: exp.Table) -> str:
    fn = source.this
    if isinstance(fn, exp.Anonymous):
        return _fold(str(fn.name))
    if isinstance(fn, exp.Func):
        return _fold(fn.key)
    return _fold(str(fn))


def check_contract(
    sql: str, graph: Graph, dialect: str = "duckdb", allow_unknown_tables: bool = False
) -> ContractResult:
    tree = check_read_only(sql, dialect)
    index = table_index(graph)
    result = ContractResult()
    literals: dict[str, list[str]] = {}
    try:
        scopes = traverse_scope(tree)
    except Exception as e:  # sqlglot cannot scope some exotic syntax; refuse rather than guess
        result.errors.append(f"Could not analyse the query structure: {type(e).__name__}: {e}")
        return result

    for cte in tree.find_all(exp.CTE):
        if _fold(cte.alias_or_name) in index:
            result.errors.append(
                f"CTE `{cte.alias_or_name}` shadows the documented table of the same name; "
                "rename the CTE."
            )

    covered: set[int] = set()
    for scope in scopes:
        if not isinstance(scope.expression, exp.Select):
            continue  # UNNEST / LATERAL helper scopes list outer tables they do not read
        for alias, source in scope.sources.items():
            if not isinstance(source, exp.Table):
                continue  # a CTE or derived table: checked in its own scope
            if source.find_ancestor(exp.Select) is not scope.expression:
                continue  # an outer table seen from a correlated subquery
            covered.add(id(source))
            if isinstance(source.this, exp.Func):
                fname = _function_name(source)
                if fname not in ALLOWED_TABLE_FUNCTIONS:
                    result.errors.append(f"Table function `{fname}` in FROM is not allowed.")
                continue
            if isinstance(source.this, exp.Literal):
                result.errors.append(
                    f"Reading a file or URL as a table ({source.this}) is not allowed."
                )
                continue
            name = _qualified(source)
            node = _lookup(index, source)
            if node is None:
                msg = f"Table {name} is not documented in the knowledge graph."
                (result.warnings if allow_unknown_tables else result.errors).append(msg)
                continue
            if node.id not in result.tables:
                result.tables.append(node.id)
            table_alias = source.args.get("alias")
            if table_alias is not None and table_alias.columns:
                result.errors.append(
                    f"The alias `{alias}` renames the columns of {node.id}; use the documented "
                    "column names (rename in the SELECT list instead)."
                )
                continue
            have: set[str] | None = None
            for f in node.get("mandatory_filters") or []:
                if have is None:
                    have = _scope_predicates(
                        scope, alias, _unique_columns(scope, alias, index), dialect
                    )
                want, shown = _required(f, str(node.get("alias", alias)), alias, dialect)
                if not want & have:
                    reason = f" ({f['reason']})" if f.get("reason") else ""
                    result.errors.append(
                        f"Missing mandatory filter on {node.id}: add `{shown}` as a top-level "
                        f"AND condition where `{alias}` is read (in WHERE, or in the ON of an "
                        f"inner join or of the LEFT JOIN that brings `{alias}` in){reason}"
                    )
            for col, values in (node.get("known_literals") or {}).items():
                literals[_fold(col)] = [str(v) for v in values]

    cte_names = {_fold(cte.alias_or_name) for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not table.db and _fold(table.name) in cte_names:
            continue  # a reference to a CTE (CTEs may not shadow documented tables)
        if id(table) not in covered and table.this is not None:
            label = _qualified(table) or "a table expression"
            result.errors.append(
                f"Could not verify how {label} is read (unsupported construct such as PIVOT or "
                "SUMMARIZE); rewrite it as a plain SELECT."
            )
            break
    result.warnings += _literal_checks(tree, literals)
    result.warnings += _column_checks(scopes, index)
    return result
