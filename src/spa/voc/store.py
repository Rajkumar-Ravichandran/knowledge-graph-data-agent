"""Read transcripts from a DuckDB warehouse (read-only)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from spa.sql.duckdb_safe import connect_readonly

REQUIRED_COLUMNS = ("contact_id", "contact_date", "topic", "transcript")


def load_transcripts(
    db_path: str | Path,
    table: str = "transcripts",
    start: date | str | None = None,
    end: date | str | None = None,
) -> pd.DataFrame:
    """Load transcripts, optionally restricted to ``[start, end]`` by ``contact_date``.

    Raises:
        FileNotFoundError: The database does not exist.
        RuntimeError: The table is missing (run ``scripts/voc_setup.sh`` or
            ``python -m spa.data.transcripts``).
    """
    path = Path(db_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"{path} not found")
    if not table.isidentifier():
        raise ValueError(f"invalid table name {table!r}")
    con = connect_readonly(path)
    try:
        names = {
            r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()
        }
        if table not in names:
            raise RuntimeError(
                f"no '{table}' table in {path}; create it with `python -m spa.data.transcripts`"
            )
        sql = f"SELECT * FROM {table}"
        params: list[object] = []
        clauses = []
        if start is not None:
            clauses.append("contact_date >= ?")
            params.append(pd.Timestamp(start).date())
        if end is not None:
            clauses.append("contact_date < ?")
            params.append(pd.Timestamp(end).date() + timedelta(days=1))
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        df = con.execute(sql + " ORDER BY contact_id", params).fetchdf()
    finally:
        con.close()
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise RuntimeError(f"transcripts table is missing columns: {missing}")
    df["contact_date"] = pd.to_datetime(df["contact_date"])
    return df
