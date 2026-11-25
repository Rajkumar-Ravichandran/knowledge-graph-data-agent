#!/usr/bin/env python3
"""PreToolUse hook: block shell commands that would run mutating SQL.

Reads the hook event as JSON on stdin. For a Bash tool call it inspects the command:

- arguments to `spa sql` (or `python -m spa.cli sql`), including `--file` contents and
  heredoc bodies, are treated as SQL and any mutating keyword blocks the call;
- any other argument, or quoted string inside an argument, that starts like a query
  (SELECT/WITH) gets the same keyword scan; anything else is blocked only when it contains
  a full mutating statement shape (`DELETE FROM`, `DROP TABLE`, `UPDATE x SET`, ...),
  including DuckDB's file and extension commands (`COPY (...) TO`, `ATTACH '...'`,
  `EXPORT DATABASE`, a bare `INSTALL x` or `LOAD x` statement).

String literals, quoted identifiers, comments and `AS <word>` aliases are ignored.
Exit code 2 blocks the call and the message on stderr is shown to the agent.

This is a second line of defence. The SQL executor's AST guard is the real enforcement, so
the hook fails open (exit 0) on input it cannot parse rather than breaking the session.
Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys

# Keywords that never belong in a read-only query, grouped by what they would change. Inside
# text that starts like a query (or is `spa sql` input) any of them blocks the call; a CTE body
# such as `WITH x AS (DELETE ... RETURNING *)` is caught the same way.
_KEYWORD_GROUPS: dict[str, tuple[str, ...]] = {
    "rows": ("INSERT", "UPDATE", "DELETE", "MERGE", "TRUNCATE"),
    "schema": ("CREATE", "DROP", "ALTER"),
    "files and databases": ("COPY", "EXPORT", "IMPORT", "ATTACH", "DETACH"),
    "extensions and settings": ("INSTALL", "LOAD", "PRAGMA", "CALL", "CHECKPOINT", "VACUUM"),
    "permissions": ("GRANT", "REVOKE"),
}
MUTATING = frozenset(word for group in _KEYWORD_GROUPS.values() for word in group)

QUERY_START_RE = re.compile(r"^\s*\(?\s*(SELECT|WITH)\s", re.I)

_OBJ = r"(?:TABLE|VIEW|SCHEMA|DATABASE|INDEX|SEQUENCE|FUNCTION|MACRO|TYPE)"
_IDENT = r"[\w.$]+"
STATEMENT_RE = re.compile(
    rf"""\b(?:
        INSERT\s+(?:INTO|OVERWRITE)\b
      | UPDATE\s+{_IDENT}(?:\s+(?:AS\s+)?\w+)?\s+SET\b
      | DELETE\s+FROM\b
      | CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+)?{_OBJ}\b
      | DROP\s+{_OBJ}\b
      | ALTER\s+{_OBJ}\b
      | TRUNCATE\s+TABLE\b
      | MERGE\s+INTO\b
      | COPY\s+(?:INTO\b|{_IDENT}\s+(?:FROM|TO)\b)
      | COPY\s*\(.*?\)\s*TO\b
      | (?:EXPORT|IMPORT)\s+DATABASE\b
      | ATTACH\s+(?:DATABASE\s+)?(?:IF\s+NOT\s+EXISTS\s+)?''
      | DETACH\s+DATABASE\b
      | GRANT\s+[\w\s,]+?\s+(?:ON|TO)\b
      | REVOKE\s+[\w\s,]+?\s+(?:ON|FROM)\b
    )""",
    re.I | re.X | re.S,
)
# Commands recognised only where a statement begins (start of text or after `;`), so prose
# such as "pip install duckdb" is left alone.
STATEMENT_START_RE = re.compile(
    r"(?:^|;)\s*(?:FORCE\s+)?(?:INSTALL|LOAD)\s+\w+\s*(?:FROM\s+\S+\s*)?(?:;|$)", re.I | re.M
)

WORD_RE = re.compile(r"[A-Za-z_][\w$]*(?:\s*\.\s*[A-Za-z_][\w$]*)*")
INNER_STRING_RE = re.compile(
    r'"""(.*?)"""|\'\'\'(.*?)\'\'\'|"((?:[^"\\]|\\.)*)"|\'([^\']*)\'', re.S
)
HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n[ \t]*\2[ \t]*(?=\n|$)", re.S)

SHELL_OPERATORS = frozenset({"&&", "||", "|", "&", "(", ")"})
VALUE_FLAGS = frozenset({"--out", "-o", "--format", "--limit", "--backend", "--cache", "--db"})
FILE_FLAGS = frozenset({"--file", "-f"})
SQL_FLAGS = frozenset({"--sql", "-q", "--query"})


def strip_sql_noise(sql: str) -> str:
    """Replace comments, string literals and quoted identifiers with neutral placeholders."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            out.append(" ")
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        if sql.startswith("$$", i):
            j = sql.find("$$", i + 2)
            i = n if j < 0 else j + 2
            out.append(" '' ")
            continue
        c = sql[i]
        if c in "'\"`":
            j = i + 1
            while j < n:
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            i = j + 1
            out.append(" '' " if c == "'" else " _quoted_ident ")
            continue
        out.append(c)
        i += 1
    return "".join(out)


def find_mutating_keyword(sql: str) -> str | None:
    """First mutating keyword used as a keyword (not a literal, comment, alias or column)."""
    prev, end = "", 0
    clean = strip_sql_noise(sql)
    for m in WORD_RE.finditer(clean):
        word = m.group(0)
        # `AS (` opens a CTE or subquery body, so the next word is a statement, not an alias.
        after_as = prev == "AS" and "(" not in clean[end : m.start()]
        prev, end = word.upper(), m.end()
        if "." in word:
            prev = ""
            continue
        if prev in MUTATING and not after_as:
            return prev
    return None


def find_mutating_statement(text: str) -> str | None:
    clean = strip_sql_noise(text)
    m = STATEMENT_RE.search(clean) or STATEMENT_START_RE.search(clean)
    if not m:
        return None
    return re.sub(r"\W", " ", m.group(0)).split()[0].upper()


def check_candidate(text: str) -> str | None:
    """Scan free text that may or may not be SQL."""
    if QUERY_START_RE.match(text):
        return find_mutating_keyword(text)
    return find_mutating_statement(text)


def _is_spa(token: str) -> bool:
    base = os.path.basename(token)
    return base in {"spa", "spa.cli"}


def _read_file(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def spa_sql_texts(tokens: list[str]) -> list[str]:
    """SQL passed to each `spa sql` invocation in the token list."""
    texts: list[str] = []
    i = 0
    while i < len(tokens):
        if _is_spa(tokens[i]) and i + 1 < len(tokens) and tokens[i + 1] == "sql":
            j = i + 2
            parts: list[str] = []
            while j < len(tokens) and tokens[j] not in SHELL_OPERATORS:
                tok = tokens[j]
                flag, _, inline = tok.partition("=")
                if flag in FILE_FLAGS or flag in SQL_FLAGS or flag in VALUE_FLAGS:
                    value = inline if inline else (tokens[j + 1] if j + 1 < len(tokens) else "")
                    if flag in FILE_FLAGS:
                        parts.append(_read_file(value))
                    elif flag in SQL_FLAGS:
                        parts.append(value)
                    j += 1 if inline else 2
                    continue
                if not tok.startswith("-") and tok not in {"<<", "<<-", "<", ";"}:
                    parts.append(tok)
                j += 1
            texts.append(" ".join(parts))
            i = j
        else:
            i += 1
    return texts


def tokenize(command: str) -> list[str] | None:
    lexer = shlex.shlex(command, posix=True, punctuation_chars="|&;()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return None


def check_command(command: str) -> str | None:
    """Return a reason string if the command should be blocked, else None."""
    heredocs = [m.group(3) for m in HEREDOC_RE.finditer(command)]
    stripped = HEREDOC_RE.sub(lambda m: command[m.start() : m.start(3)].split("\n")[0], command)

    tokens = tokenize(stripped)
    if tokens is None:
        if re.search(r"\bspa(?:\.cli)?\s+sql\b", command):
            kw = find_mutating_keyword(command.split("sql", 1)[1])
        else:
            kw = check_candidate(command)
        return f"{kw} in shell command" if kw else None

    invokes_spa_sql = bool(spa_sql_texts(tokens) or re.search(r"\bspa(?:\.cli)?\s+sql\b", stripped))

    for sql in spa_sql_texts(tokens):
        kw = find_mutating_keyword(sql)
        if kw:
            return f"{kw} in `spa sql` input"

    for body in heredocs:
        kw = find_mutating_keyword(body) if invokes_spa_sql else check_candidate(body)
        if kw:
            return f"{kw} in heredoc SQL"

    for tok in tokens:
        if tok in SHELL_OPERATORS or len(tok) < 6:
            continue
        candidates = [tok]
        for m in INNER_STRING_RE.finditer(tok):
            candidates.append(next(g for g in m.groups() if g is not None))
        for text in candidates:
            kw = check_candidate(text)
            if kw:
                return f"{kw} statement in shell command"
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(event, dict) or event.get("tool_name") != "Bash":
        return 0
    command = (event.get("tool_input") or {}).get("command") or ""
    if not isinstance(command, str) or not command.strip():
        return 0
    reason = check_command(command)
    if reason is None:
        return 0
    print(
        f"Blocked by guard_mutating_sql: {reason}. This agent is read-only. "
        "Rewrite the query as a SELECT and run it through `spa sql`; "
        "do not try to work around the guard or the query contract.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
