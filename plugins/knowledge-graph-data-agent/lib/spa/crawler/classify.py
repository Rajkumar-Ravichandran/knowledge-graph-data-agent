"""Decide which extractor (if any) handles a file."""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import PurePosixPath


class Category(StrEnum):
    SQL = "sql"
    PYTHON_SQL = "python_sql"
    CONFIG = "config"
    DOC = "doc"
    SKIP = "skip"


SQL_EXT = {".sql", ".hql", ".ddl"}
CONFIG_EXT = {".yml", ".yaml", ".json", ".toml", ".ini", ".cfg"}
DOC_EXT = {".md", ".rst", ".txt"}
CODE_EXT = {".py", ".ipynb", ".scala"}
SKIP_NAMES = {"package-lock.json", "poetry.lock", "uv.lock", "Pipfile.lock", "yarn.lock"}

_SQL_HINT = re.compile(r"\bselect\b[\s\S]{1,2000}?\bfrom\b|\binsert\s+(into|overwrite)\b", re.I)


def looks_like_sql(text: str) -> bool:
    return bool(_SQL_HINT.search(text))


def classify(path: str, content: str = "") -> Category:
    p = PurePosixPath(path)
    ext = p.suffix.lower()
    if p.name in SKIP_NAMES or p.name.startswith("."):
        return Category.SKIP
    if ext in SQL_EXT:
        return Category.SQL
    if ext in CODE_EXT:
        return Category.PYTHON_SQL if looks_like_sql(content) else Category.SKIP
    if ext in CONFIG_EXT:
        return Category.CONFIG
    if ext in DOC_EXT:
        return Category.DOC
    return Category.SKIP
