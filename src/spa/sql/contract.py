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
- String literals compared with a column that has `known_literals` are checked against the
  known values. Supported casts and case functions are resolved; unknown values and string
  expressions that cannot be resolved produce warnings.
- A column qualified with a documented table's alias (`c.chanel`) must be one of that table's
  documented columns (warning, with a spelling suggestion).
"""

from __future__ import annotations

import difflib
import itertools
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


def _identifier_key(
    name: object, quoted: bool = False, case_sensitive_quoted_identifiers: bool = False
) -> str:
    if case_sensitive_quoted_identifiers and quoted:
        return f"Q:{name}"
    return f"U:{_fold(name)}"


def _documented_identifier_keys(name: object, case_sensitive_quoted_identifiers: bool) -> set[str]:
    if case_sensitive_quoted_identifiers:
        return {f"Q:{name}", f"U:{_fold(name)}"}
    return {f"U:{_fold(name)}"}


def _identifier_parts(table: exp.Table) -> list[exp.Expression]:
    return [part for part in (table.args.get("catalog"), table.args.get("db"), table.this) if part]


def _identifier_value(part: exp.Expression) -> tuple[str, bool]:
    if isinstance(part, exp.Identifier):
        return str(part.this), bool(part.args.get("quoted"))
    return str(part), False


def _strict_table_index(graph: Graph, dialect: str) -> dict[tuple[str, ...], Node | None]:
    """Index documented names in both folded and exact forms for quoted SQL identifiers."""
    out: dict[tuple[str, ...], Node | None] = {}
    for node in graph.of_type("table"):
        full_name = str(node.get("full_name", node.id))
        try:
            parsed = sqlglot.parse_one(f"SELECT * FROM {full_name}", read=dialect)
            table = parsed.find(exp.Table)
            parts = _identifier_parts(table) if table is not None else []
        except sqlglot.errors.ParseError:
            parts = [exp.to_identifier(part.strip()) for part in full_name.split(".")]
        choices = [_documented_identifier_keys(_identifier_value(part)[0], True) for part in parts]
        if not choices:
            choices = [_documented_identifier_keys(full_name, True)]
        for key in itertools.product(*choices):
            normalized = tuple(key)
            if normalized in out and out[normalized] is not node:
                out[normalized] = None
            else:
                out[normalized] = node
    return out


def _table_key(table: exp.Table, case_sensitive_quoted_identifiers: bool) -> tuple[str, ...]:
    return tuple(
        _identifier_key(name, quoted, case_sensitive_quoted_identifiers)
        for name, quoted in map(_identifier_value, _identifier_parts(table))
    )


def _source_alias(source: exp.Expression) -> exp.Identifier:
    alias = source.args.get("alias")
    if isinstance(alias, exp.TableAlias) and isinstance(alias.this, exp.Identifier):
        return alias.this.copy()
    base = source.args.get("this")
    if isinstance(base, exp.Identifier):
        return base.copy()
    return exp.to_identifier(source.alias_or_name)


def _alias_key(source: exp.Expression, case_sensitive_quoted_identifiers: bool) -> str:
    name, quoted = _identifier_value(_source_alias(source))
    return _identifier_key(name, quoted, case_sensitive_quoted_identifiers)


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


def _qualified(table: exp.Table, case_sensitive_quoted_identifiers: bool = False) -> str:
    parts = [name for name, _quoted in map(_identifier_value, _identifier_parts(table))]
    name = ".".join(parts)
    return name if case_sensitive_quoted_identifiers else _fold(name)


def _lookup(
    index: dict,
    table: exp.Table,
    case_sensitive_quoted_identifiers: bool = False,
) -> Node | None:
    if case_sensitive_quoted_identifiers:
        node = index.get(_table_key(table, True))
        db = table.args.get("db")
        table_name, quoted = _identifier_value(table.this)
        if node is None and db is not None:
            db_name, db_quoted = _identifier_value(db)
            default_schema = db_name == "main" if db_quoted else _fold(db_name) == "main"
            if default_schema:
                node = index.get((_identifier_key(table_name, quoted, True),))
        return node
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


def _canonical(
    e: exp.Expression,
    alias: exp.Identifier,
    qualify: set[str],
    dialect: str,
    case_sensitive_quoted_identifiers: bool = False,
) -> set[str]:
    """Normalize predicates while optionally preserving the case of quoted identifiers."""
    e = _bool_normal(e.copy())
    for col in e.find_all(exp.Column):
        name, quoted = _identifier_value(col.this)
        if (
            not col.table
            and _identifier_key(name, quoted, case_sensitive_quoted_identifiers) in qualify
        ):
            col.set("table", alias.copy())
    for ident in e.find_all(exp.Identifier):
        name, quoted = _identifier_value(ident)
        if case_sensitive_quoted_identifiers and quoted:
            continue
        name = _fold(name)
        ident.set("this", name)
        # Unquote only plain names: `"c.is_test"` (one identifier containing a dot) must never
        # render like `c.is_test` (column is_test of alias c).
        ident.set("quoted", not re.fullmatch(r"[a-z_][a-z0-9_$]*", name))
    forms = {e.sql(dialect=dialect, comments=False)}
    if isinstance(e, exp.EQ | exp.NEQ):
        swapped = type(e)(this=e.expression.copy(), expression=e.this.copy())
        forms.add(swapped.sql(dialect=dialect, comments=False))
    return forms


def _required(
    f: dict,
    canonical_alias: str,
    alias: exp.Identifier,
    dialect: str,
    case_sensitive_quoted_identifiers: bool = False,
) -> tuple[set[str], str]:
    """Normalised forms of a mandatory predicate rewritten onto `alias`, and a display form."""
    pred = sqlglot.parse_one(str(f["sql"]), read=dialect)
    for col in pred.find_all(exp.Column):
        qualifier = _identifier_value(col.args["table"]) if col.table else ("", False)
        if not col.table or _identifier_key(
            *qualifier, case_sensitive_quoted_identifiers
        ) == _identifier_key(canonical_alias, False, case_sensitive_quoted_identifiers):
            col.set("table", alias.copy())
    return (
        _canonical(pred, alias, set(), dialect, case_sensitive_quoted_identifiers),
        pred.sql(dialect=dialect),
    )


def _scope_predicates(
    scope: Scope,
    source: exp.Expression,
    qualify: set[str],
    dialect: str,
    case_sensitive_quoted_identifiers: bool = False,
) -> set[str]:
    """Normalised predicates that remove every unwanted row read from `alias` in this scope."""
    select = scope.expression
    where = select.args.get("where")
    preds = _conjuncts(where.this if where else None)
    from_ = select.args.get("from_") or select.args.get("from")
    seen = (
        [_alias_key(from_.this, case_sensitive_quoted_identifiers)]
        if from_ is not None and from_.this
        else []
    )
    target = _alias_key(source, case_sensitive_quoted_identifiers)
    alias = _source_alias(source)
    for join in select.args.get("joins") or []:
        joined = (
            _alias_key(join.this, case_sensitive_quoted_identifiers)
            if join.this is not None
            else ""
        )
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
        out |= _canonical(p, alias, qualify, dialect, case_sensitive_quoted_identifiers)
    return out


def _unique_columns(
    scope: Scope,
    source: exp.Expression,
    index: dict,
    case_sensitive_quoted_identifiers: bool = False,
) -> set[str]:
    """Keys for unqualified columns that can only mean this table in the current scope."""

    def cols(src: exp.Expression) -> set[str]:
        node = (
            _lookup(index, src, case_sensitive_quoted_identifiers)
            if isinstance(src, exp.Table)
            else None
        )
        return (
            set().union(
                *(
                    _documented_identifier_keys(c, case_sensitive_quoted_identifiers)
                    for c in (node.get("columns") or {})
                )
            )
            if node
            else set()
        )

    mine = cols(source)
    others: set[str] = set()
    for src in scope.sources.values():
        if src is not source:
            others |= cols(src) if isinstance(src, exp.Table) else {"*"}
    if "*" in others:  # a derived table or CTE could define any column name
        return set() if len(scope.sources) > 1 else mine
    return mine - others


def _literal_checks(
    tree: exp.Expression,
    literals: dict[str, list[str]],
    case_sensitive_quoted_identifiers: bool = False,
) -> list[str]:
    warnings = []
    pairs: list[tuple[exp.Column, str | None]] = []
    for cmp in tree.find_all(exp.EQ, exp.NEQ):
        left, right = cmp.left, cmp.right
        if isinstance(left, exp.Column):
            value = _string_literal_value(right)
            if value is not None or _contains_string_literal(right):
                pairs.append((left, value))
        elif isinstance(right, exp.Column):
            value = _string_literal_value(left)
            if value is not None or _contains_string_literal(left):
                pairs.append((right, value))
    for in_ in tree.find_all(exp.In):
        if isinstance(in_.this, exp.Column):
            for v in in_.expressions:
                value = _string_literal_value(v)
                if value is not None or _contains_string_literal(v):
                    pairs.append((in_.this, value))
    for col, value in pairs:
        name, quoted = _identifier_value(col.this)
        key = _identifier_key(name, quoted, case_sensitive_quoted_identifiers)
        allowed = literals.get(key)
        if not allowed:
            continue
        if value is None:
            warnings.append(
                f"A string expression for {col.name} could not be checked "
                "against its known values."
            )
            continue
        if value in allowed:
            continue
        match = next((a for a in allowed if _fold(a) == _fold(value)), None)
        hint = f" Did you mean '{match}'?" if match else f" Known values: {', '.join(allowed)}."
        warnings.append(f"'{value}' is not a known value of {col.name}.{hint}")
    return warnings


def _string_literal_value(expression: exp.Expression) -> str | None:
    """Resolve a string literal through safe casts and common case functions."""
    if isinstance(expression, exp.Literal) and expression.is_string:
        return expression.this
    if isinstance(expression, (exp.Cast, exp.TryCast)):
        target = expression.args.get("to")
        if (
            isinstance(target, exp.DataType)
            and target.this in {exp.DataType.Type.TEXT, exp.DataType.Type.VARCHAR}
            and not target.expressions
        ):
            return _string_literal_value(expression.this)
    if isinstance(expression, exp.Lower):
        value = _string_literal_value(expression.this)
        return value.lower() if value is not None and value.isascii() else None
    if isinstance(expression, exp.Upper):
        value = _string_literal_value(expression.this)
        return value.upper() if value is not None and value.isascii() else None
    return None


def _contains_string_literal(expression: exp.Expression) -> bool:
    return any(literal.is_string for literal in expression.find_all(exp.Literal))


def _column_checks(
    scopes: list[Scope],
    index: dict,
    case_sensitive_quoted_identifiers: bool = False,
) -> list[str]:
    warnings, seen = [], set()
    for scope in scopes:
        aliases = {
            _alias_key(src, case_sensitive_quoted_identifiers): node
            for name, src in scope.sources.items()
            if isinstance(src, exp.Table)
            and (node := _lookup(index, src, case_sensitive_quoted_identifiers)) is not None
        }
        for col in scope.columns:
            qualifier_name = col.table if col.table else ""
            qualifier = (
                _identifier_key(
                    *_identifier_value(col.args["table"]), case_sensitive_quoted_identifiers
                )
                if qualifier_name
                else ""
            )
            node = aliases.get(qualifier)
            name, quoted = _identifier_value(col.this)
            column_key = _identifier_key(name, quoted, case_sensitive_quoted_identifiers)
            if node is None or not col.name or (qualifier, column_key) in seen:
                continue
            seen.add((qualifier, column_key))
            documented = [str(c) for c in node.get("columns") or {}]
            documented_keys = (
                set().union(
                    *(
                        _documented_identifier_keys(c, case_sensitive_quoted_identifiers)
                        for c in documented
                    )
                )
                if documented
                else set()
            )
            if documented and column_key not in documented_keys:
                query_name = name if case_sensitive_quoted_identifiers and quoted else _fold(name)
                candidates = (
                    documented
                    if case_sensitive_quoted_identifiers and quoted
                    else [_fold(value) for value in documented]
                )
                close = difflib.get_close_matches(query_name, candidates, n=1)
                suggestion = documented[candidates.index(close[0])] if close else None
                hint = f" Did you mean `{qualifier_name}.{suggestion}`?" if suggestion else ""
                warnings.append(
                    f"Column `{qualifier_name}.{col.name}` is not documented on {node.id}.{hint}"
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
    sql: str,
    graph: Graph,
    dialect: str = "duckdb",
    allow_unknown_tables: bool = False,
    case_sensitive_quoted_identifiers: bool = False,
) -> ContractResult:
    """Check a query against the KG; optionally preserve case in quoted identifiers.

    The default folds quoted and unquoted identifiers as before. Set
    ``case_sensitive_quoted_identifiers`` for backends where quoted table, column, and alias
    names are case-sensitive; unquoted identifiers continue to use ASCII case folding.
    """
    tree = check_read_only(sql, dialect)
    index = (
        _strict_table_index(graph, dialect)
        if case_sensitive_quoted_identifiers
        else table_index(graph)
    )
    result = ContractResult()
    literals: dict[str, list[str]] = {}
    try:
        scopes = traverse_scope(tree)
    except Exception as e:  # sqlglot cannot scope some exotic syntax; refuse rather than guess
        result.errors.append(f"Could not analyse the query structure ({type(e).__name__}).")
        return result

    for cte in tree.find_all(exp.CTE):
        cte_alias = cte.args.get("alias")
        cte_identifier = cte_alias.this if isinstance(cte_alias, exp.TableAlias) else None
        if case_sensitive_quoted_identifiers:
            cte_key = (
                _identifier_key(*_identifier_value(cte_identifier), True)
                if isinstance(cte_identifier, exp.Identifier)
                else _identifier_key(cte.alias_or_name, False, True)
            )
            shadows_table = (cte_key,) in index
        else:
            shadows_table = _fold(cte.alias_or_name) in index
        if shadows_table:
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
            name = _qualified(source, case_sensitive_quoted_identifiers)
            node = _lookup(index, source, case_sensitive_quoted_identifiers)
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
                        scope,
                        source,
                        _unique_columns(scope, source, index, case_sensitive_quoted_identifiers),
                        dialect,
                        case_sensitive_quoted_identifiers,
                    )
                actual_alias = _source_alias(source)
                want, shown = _required(
                    f,
                    str(node.get("alias", alias)),
                    actual_alias,
                    dialect,
                    case_sensitive_quoted_identifiers,
                )
                if not want & have:
                    reason = f" ({f['reason']})" if f.get("reason") else ""
                    result.errors.append(
                        f"Missing mandatory filter on {node.id}: add `{shown}` as a top-level "
                        f"AND condition where `{alias}` is read (in WHERE, or in the ON of an "
                        f"inner join or of the LEFT JOIN that brings `{alias}` in){reason}"
                    )
            for col, values in (node.get("known_literals") or {}).items():
                for key in _documented_identifier_keys(col, case_sensitive_quoted_identifiers):
                    literals[key] = [str(v) for v in values]

    cte_names = set()
    for cte in tree.find_all(exp.CTE):
        cte_alias = cte.args.get("alias")
        cte_identifier = cte_alias.this if isinstance(cte_alias, exp.TableAlias) else None
        cte_names.add(
            _identifier_key(*_identifier_value(cte_identifier), True)
            if case_sensitive_quoted_identifiers and isinstance(cte_identifier, exp.Identifier)
            else _identifier_key(cte.alias_or_name, False, case_sensitive_quoted_identifiers)
        )
    for table in tree.find_all(exp.Table):
        table_name = _identifier_value(table.this)
        cte_key = _identifier_key(*table_name, case_sensitive_quoted_identifiers)
        if not table.db and cte_key in cte_names:
            continue  # a reference to a CTE (CTEs may not shadow documented tables)
        if id(table) not in covered and table.this is not None:
            label = _qualified(table, case_sensitive_quoted_identifiers) or "a table expression"
            result.errors.append(
                f"Could not verify how {label} is read (unsupported construct such as PIVOT or "
                "SUMMARIZE); rewrite it as a plain SELECT."
            )
            break
    result.warnings += _literal_checks(tree, literals, case_sensitive_quoted_identifiers)
    result.warnings += _column_checks(scopes, index, case_sensitive_quoted_identifiers)
    return result
