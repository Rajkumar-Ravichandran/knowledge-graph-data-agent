"""Pull structured facts out of SQL, Python-with-SQL, config and documentation files.

SQL is parsed with sqlglot: tables read and written, columns referenced per table, output
expressions, aggregate (metric-like) expressions, WHERE predicates, joins and CTE names. When
a statement does not parse, a regex fallback still recovers FROM/JOIN table names.
"""

from __future__ import annotations

import configparser
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import sqlglot
import yaml
from sqlglot import exp

from spa.crawler.classify import Category, looks_like_sql

UNATTRIBUTED = "?"
_TABLE_REF = re.compile(r"^[A-Za-z_][\w]*\.[A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)?$")
_NOT_TABLE_SUFFIX = {
    "py",
    "sql",
    "yml",
    "yaml",
    "json",
    "md",
    "txt",
    "csv",
    "com",
    "org",
    "net",
    "io",
    "html",
    "toml",
    "cfg",
    "ini",
    "sh",
    "log",
    "parquet",
    "gz",
    "zip",
}
_RULE_KEY = re.compile(
    r"(threshold|target|goal|min|max|limit|filter|exclude|include|window|lookback|sla|cutoff)", re.I
)
_FROM_JOIN = re.compile(r"\b(?:from|join)\s+([A-Za-z_][\w.]*)", re.I)
_PY_STRING = re.compile(r'(?:[rfbuRFBU]{0,2})("""|\'\'\')(.*?)\1', re.S)
_FSTRING_EXPR = re.compile(r"\{[^{}]*\}")
_DOC_SQL = re.compile(r"```(?:sql|SQL)\s*\n(.*?)```", re.S)
_BACKTICK_REF = re.compile(r"`([A-Za-z_]\w*\.[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)`")


@dataclass
class SQLFacts:
    source_tables: list[str] = field(default_factory=list)
    target_tables: list[str] = field(default_factory=list)
    columns: dict[str, list[str]] = field(default_factory=dict)
    outputs: list[tuple[str, str]] = field(default_factory=list)
    aggregates: list[tuple[str, str]] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)
    joins: list[tuple[str, str]] = field(default_factory=list)
    ctes: list[str] = field(default_factory=list)
    statements: list[str] = field(default_factory=list)
    parse_errors: int = 0

    def merge(self, other: SQLFacts) -> None:
        for name in (
            "source_tables",
            "target_tables",
            "outputs",
            "aggregates",
            "filters",
            "joins",
            "ctes",
            "statements",
        ):
            mine = getattr(self, name)
            mine.extend(x for x in getattr(other, name) if x not in mine)
        for table, cols in other.columns.items():
            have = self.columns.setdefault(table, [])
            have.extend(c for c in cols if c not in have)
        self.parse_errors += other.parse_errors


@dataclass
class ConfigFacts:
    format: str = ""
    keys: list[str] = field(default_factory=list)
    table_refs: list[str] = field(default_factory=list)
    rules: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""


@dataclass
class DocFacts:
    title: str = ""
    headings: list[tuple[int, str]] = field(default_factory=list)
    table_refs: list[str] = field(default_factory=list)
    summary: str = ""


@dataclass
class FileFacts:
    path: str
    category: Category
    sql: SQLFacts | None = None
    config: ConfigFacts | None = None
    doc: DocFacts | None = None

    def tables(self) -> list[str]:
        out: list[str] = []
        if self.sql:
            out += self.sql.source_tables + self.sql.target_tables
        if self.config:
            out += self.config.table_refs
        if self.doc:
            out += self.doc.table_refs
        return list(dict.fromkeys(out))


# --------------------------------------------------------------------------- SQL


def _table_name(t: exp.Table) -> str:
    return ".".join(p for p in (t.catalog, t.db, t.name) if p).lower()


def _target_of(stmt: exp.Expression) -> str | None:
    if isinstance(stmt, exp.Insert | exp.Create | exp.Merge):
        node = stmt.this
        if isinstance(node, exp.Schema):
            node = node.this
        if isinstance(node, exp.Table):
            return _table_name(node)
    return None


def _conjuncts(condition: exp.Expression) -> list[exp.Expression]:
    if isinstance(condition, exp.And):
        return _conjuncts(condition.left) + _conjuncts(condition.right)
    if isinstance(condition, exp.Paren):
        return _conjuncts(condition.this) if isinstance(condition.this, exp.And) else [condition]
    return [condition]


def _facts_from_tree(tree: exp.Expression, dialect: str | None) -> SQLFacts:
    facts = SQLFacts(statements=[tree.sql(dialect=dialect)])
    facts.ctes = [c.alias_or_name.lower() for c in tree.find_all(exp.CTE)]
    target = _target_of(tree)
    if target:
        facts.target_tables.append(target)
    aliases: dict[str, str] = {}
    for t in tree.find_all(exp.Table):
        name = _table_name(t)
        if not t.name or name in facts.ctes:
            continue
        aliases[t.name.lower()] = name
        if t.alias:
            aliases[t.alias.lower()] = name
        if name != target and name not in facts.source_tables:
            facts.source_tables.append(name)
    single = facts.source_tables[0] if len(facts.source_tables) == 1 else None
    output_names = set()
    select = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if select is not None:
        for e in select.expressions:
            name = e.alias_or_name
            output_names.add(name.lower())
            facts.outputs.append((name, e.sql(dialect=dialect)))
            if e.find(exp.AggFunc):
                facts.aggregates.append((name, e.unalias().sql(dialect=dialect)))
    for col in tree.find_all(exp.Column):
        name = col.name.lower()
        if not name or name == "*":
            continue
        qualifier = col.table.lower() if col.table else ""
        if qualifier:
            table = aliases.get(qualifier)
            if table is None:  # a CTE or subquery alias
                continue
        else:
            if name in output_names and single is None:
                continue
            table = single or UNATTRIBUTED
        cols = facts.columns.setdefault(table, [])
        if name not in cols:
            cols.append(name)
    for where in tree.find_all(exp.Where):
        facts.filters += [c.sql(dialect=dialect) for c in _conjuncts(where.this)]
    for join in tree.find_all(exp.Join):
        table = join.this
        on = join.args.get("on")
        if isinstance(table, exp.Table) and _table_name(table) not in facts.ctes:
            facts.joins.append((_table_name(table), on.sql(dialect=dialect) if on else ""))
    facts.filters = list(dict.fromkeys(facts.filters))
    return facts


def _regex_tables(sql: str) -> SQLFacts:
    facts = SQLFacts(parse_errors=1)
    ctes = {m.lower() for m in re.findall(r"\b(\w+)\s+as\s*\(", sql, re.I)}
    for name in _FROM_JOIN.findall(sql):
        name = name.lower().rstrip(".")
        if name not in ctes and name not in facts.source_tables and name != "select":
            facts.source_tables.append(name)
    return facts


def split_statements(sql: str) -> list[str]:
    """Split on top-level `;`. Quotes inside `--` and `/* */` comments are not string
    delimiters ("-- don't" must not swallow the rest of the file), and a `;` in a comment
    does not end a statement."""
    parts, buf, quote = [], [], None
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if quote:
            if ch == quote:
                quote = None
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end < 0 else end
            buf.append(sql[i:end])
            i = end
            continue
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            end = n if end < 0 else end + 2
            buf.append(sql[i:end])
            i = end
            continue
        elif ch in ("'", '"'):
            quote = ch
        elif ch == ";":
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip() and not _only_comments(p)]


def _only_comments(sql: str) -> bool:
    stripped = re.sub(r"--[^\n]*|/\*.*?\*/", "", sql, flags=re.S)
    return not stripped.strip()


def extract_sql(sql: str, dialect: str | None = None) -> SQLFacts:
    facts = SQLFacts()
    for stmt in split_statements(sql):
        try:
            tree = sqlglot.parse_one(stmt, read=dialect)
        except (sqlglot.errors.ParseError, sqlglot.errors.TokenError, ValueError):
            facts.merge(_regex_tables(stmt))
            continue
        if tree is None:
            continue
        facts.merge(_facts_from_tree(tree, dialect))
    return facts


def sql_strings_in_code(code: str) -> list[str]:
    """Triple-quoted strings that look like SQL, with f-string fields replaced by literals."""
    found = []
    for _, body in _PY_STRING.findall(code):
        if looks_like_sql(body):
            found.append(_FSTRING_EXPR.sub("__param__", body).strip())
    return found


# --------------------------------------------------------------------------- config


def _flatten(data: Any, prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(data, dict):
        for k, v in data.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            out.append((key, v))
            out += _flatten(v, key)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            out += _flatten(v, f"{prefix}[{i}]")
    return out


def _is_table_ref(value: Any) -> bool:
    if not isinstance(value, str) or not _TABLE_REF.match(value.strip()):
        return False
    return value.rsplit(".", 1)[-1].lower() not in _NOT_TABLE_SUFFIX


def _load_config(text: str, fmt: str) -> Any:
    if fmt == "json":
        return json.loads(text)
    if fmt == "toml":
        return tomllib.loads(text)
    if fmt in {"ini", "cfg"}:
        parser = configparser.ConfigParser()
        parser.read_string(text)
        return {s: dict(parser[s]) for s in parser.sections()}
    return yaml.safe_load(text)


def extract_config(text: str, path: str) -> ConfigFacts:
    fmt = PurePosixPath(path).suffix.lower().lstrip(".")
    fmt = "yaml" if fmt == "yml" else fmt
    facts = ConfigFacts(format=fmt)
    try:
        data = _load_config(text, fmt)
    except Exception as e:  # malformed config is reported, never fatal
        # Parser exceptions can echo source lines containing credentials or private values.
        facts.error = f"{type(e).__name__}: invalid {fmt} syntax"
        return facts
    for key, value in _flatten(data):
        facts.keys.append(key)
        values = value if isinstance(value, list) else [value]
        for v in values:
            if _is_table_ref(v) and v.lower() not in facts.table_refs:
                facts.table_refs.append(v.lower())
        leaf = key.rsplit(".", 1)[-1]
        scalar = isinstance(value, str | int | float | bool) or (
            isinstance(value, list) and all(isinstance(v, str | int | float | bool) for v in value)
        )
        if scalar and _RULE_KEY.search(leaf) and not _is_table_ref(value):
            facts.rules.append({"key": key, "value": value})
    return facts


# --------------------------------------------------------------------------- docs


def extract_doc(text: str) -> tuple[DocFacts, list[str]]:
    """Doc facts plus the SQL code blocks found in the document."""
    facts = DocFacts()
    in_code = False
    paragraph: list[str] = []
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            level, heading = len(m.group(1)), m.group(2).strip()
            facts.headings.append((level, heading))
            if level == 1 and not facts.title:
                facts.title = heading
            continue
        if not facts.summary:
            if line.strip():
                paragraph.append(line.strip())
            elif paragraph:
                facts.summary = " ".join(paragraph)[:400]
    if not facts.summary and paragraph:
        facts.summary = " ".join(paragraph)[:400]
    facts.table_refs = list(
        dict.fromkeys(r.lower() for r in _BACKTICK_REF.findall(text) if _is_table_ref(r))
    )
    return facts, [b.strip() for b in _DOC_SQL.findall(text)]


# --------------------------------------------------------------------------- dispatch


def extract(path: str, content: str, category: Category, dialect: str | None = None) -> FileFacts:
    facts = FileFacts(path, category)
    if category == Category.SQL:
        facts.sql = extract_sql(content, dialect)
    elif category == Category.PYTHON_SQL:
        facts.sql = SQLFacts()
        for sql in sql_strings_in_code(content):
            facts.sql.merge(extract_sql(sql, dialect))
    elif category == Category.CONFIG:
        facts.config = extract_config(content, path)
    elif category == Category.DOC:
        facts.doc, blocks = extract_doc(content)
        if blocks:
            facts.sql = SQLFacts()
            for sql in blocks:
                facts.sql.merge(extract_sql(sql, dialect))
    return facts
