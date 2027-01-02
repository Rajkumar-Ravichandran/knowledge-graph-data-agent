"""Local result cache keyed by normalised SQL, so repeated questions do not re-hit the warehouse.

Results are stored as JSON (never pickle) under the cache directory outside the repo, in
pandas' table-schema format plus the original dtypes. On read the stored dtypes are restored
(`int32` stays `int32`, `uint8` stays `uint8`). `put` decodes what it is about to write and
compares it with the frame; a frame that does not come back identical (columns, dtypes, values
to 15 significant digits) -- for example one holding INTERVAL/timedelta or TIME values, or
infinities -- is not cached at all, so a hit never returns altered data. Entries in any other
format, or that fail to decode, are treated as misses and overwritten.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import stat
import tempfile
import time
from pathlib import Path

import pandas as pd

from spa.paths import cache_dir

FORMAT = "pandas-table-v1"
_LITERAL_OR_SPACE = re.compile(r"('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\")|\s+")
# Results that depend on execution time, randomness or the active SQL identity cannot safely be
# reused from a result cache, even when the backend data snapshot has not changed.
_VOLATILE_FUNCTIONS = {
    "clock_timestamp",
    "current_catalog",
    "current_date",
    "current_database",
    "current_role",
    "current_schema",
    "current_time",
    "current_timestamp",
    "current_user",
    "gen_random_uuid",
    "localtime",
    "localtimestamp",
    "now",
    "rand",
    "random",
    "session_user",
    "statement_timestamp",
    "timeofday",
    "transaction_timestamp",
    "uuid",
}


def _valid_ttl(ttl_s: float) -> bool:
    if isinstance(ttl_s, bool):
        return False
    try:
        return math.isfinite(float(ttl_s)) and ttl_s >= 0
    except (OverflowError, TypeError, ValueError):
        return False


def _cacheable(sql: str) -> bool:
    """Whether reusing a previous result can preserve the query's meaning."""
    try:
        import sqlglot
        from sqlglot import exp

        trees = [tree for tree in sqlglot.parse(sql) if tree is not None]
    except Exception:
        # The executor rejects invalid SQL before cache access. Preserve the cache's existing
        # deterministic fallback behavior for direct callers that use opaque test keys.
        return True
    if len(trees) != 1:
        return False
    for node in trees[0].walk():
        if not isinstance(node, exp.Func):
            continue
        if isinstance(node, exp.Anonymous):
            name = str(node.name).lower()
        else:
            try:
                name = node.sql_name().lower()
            except Exception:
                name = node.key.lower()
        if name in _VOLATILE_FUNCTIONS:
            return False
    return True


def _normalize(sql: str) -> str:
    """Canonical SQL for the key: sqlglot's rendering without comments (so commented-out code
    cannot collide with live code), literal case and spacing preserved. Falls back to
    whitespace collapsing outside quotes when the SQL does not parse."""
    try:
        import sqlglot

        trees = [t for t in sqlglot.parse(sql) if t is not None]
        if len(trees) == 1:
            return trees[0].sql(comments=False)
    except Exception:  # unparseable SQL is rejected upstream; keep the key deterministic anyway
        pass
    return _LITERAL_OR_SPACE.sub(lambda m: m.group(1) or " ", sql.strip().rstrip(";").strip())


def _key(sql: str, backend: str) -> str:
    return hashlib.sha256(f"{backend}\n{_normalize(sql)}".encode()).hexdigest()[:32]


def _write_private_json(path: Path, payload: dict) -> None:
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            if hasattr(os, "fchmod"):
                os.fchmod(stream.fileno(), 0o600)
            json.dump(payload, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass
        raise


class QueryCache:
    def __init__(self, root: Path | None = None, ttl_s: float = 6 * 3600):
        if not _valid_ttl(ttl_s):
            raise ValueError("ttl_s must be finite and non-negative")
        self.root = Path(root or cache_dir() / "queries")
        self.ttl_s = ttl_s

    def _path(self, sql: str, backend: str) -> Path:
        return self.root / f"{_key(sql, backend)}.json"

    def _safe_root(self) -> bool:
        return not self.root.is_symlink() and (not self.root.exists() or self.root.is_dir())

    @staticmethod
    def _decode(payload: dict) -> pd.DataFrame:
        df = pd.read_json(io.StringIO(payload["table"]), orient="table")
        for col, dtype in payload["dtypes"].items():
            if str(df[col].dtype) != dtype:
                df[col] = df[col].astype(dtype)
        return df

    def get(self, sql: str, backend: str) -> pd.DataFrame | None:
        if not _cacheable(sql):
            return None
        path = self._path(sql, backend)
        fd = None
        try:
            if not self._safe_root() or not self.root.exists():
                return None
            if os.name != "nt":
                self.root.chmod(0o700)
            flags = os.O_RDONLY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            elif path.is_symlink():
                return None
            fd = os.open(path, flags)
            entry_stat = os.fstat(fd)
            if not stat.S_ISREG(entry_stat.st_mode):
                return None
            if time.time() - entry_stat.st_mtime > self.ttl_s:
                return None
            if os.name != "nt":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "r", encoding="utf-8") as stream:
                fd = None
                payload = json.load(stream)
            if payload.get("format") != FORMAT:
                return None
            return self._decode(payload)
        except Exception:  # any undecodable entry is a miss; the query simply runs again
            return None
        finally:
            if fd is not None:
                os.close(fd)

    def put(self, sql: str, backend: str, df: pd.DataFrame) -> None:
        """Store `df` unless it would not round-trip exactly (see the module docstring)."""
        if not _cacheable(sql) or not df.columns.is_unique:
            return
        try:
            table = df.to_json(orient="table", index=False, date_format="iso", double_precision=15)
            payload = {
                "format": FORMAT,
                "dtypes": {c: str(t) for c, t in df.dtypes.items()},
                "table": table,
            }
            back = self._decode(payload)
            pd.testing.assert_frame_equal(
                back.reset_index(drop=True), df.reset_index(drop=True), rtol=1e-13, atol=0
            )
        except Exception:  # cannot be represented faithfully: do not cache it
            return
        try:
            if not self._safe_root():
                return
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not self._safe_root():
                return
            if os.name != "nt":
                self.root.chmod(0o700)
            _write_private_json(self._path(sql, backend), payload)
        except OSError:
            # Caching is an optimization; an unavailable cache must not fail a successful query.
            return

    def clear(self) -> int:
        if not self._safe_root() or not self.root.exists():
            return 0
        if os.name != "nt":
            self.root.chmod(0o700)
        files = list(self.root.glob("*.json"))
        for f in files:
            f.unlink()
        return len(files)
