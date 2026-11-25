"""Scaffolding for building a new solution on the template.

- `new_domain` creates `knowledge_graph/domains/<name>/` with the typed directories and a
  README, so a new subject area gets the same validation, resolver and contract for free.
- `draft_table_node` introspects a warehouse table and stages a `table` node for review:
  columns come from the warehouse; grain, filters and caveats are left for a person to fill.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from spa.kg import review
from spa.paths import KG_ROOT
from spa.sql.backends import Backend, get_backend
from spa.sql.guard import check_read_only

DOMAIN_DIRS = ("metrics", "tables", "segments", "dimensions", "sql-patterns", "lexicon")
_NAME = re.compile(r"^[a-z][a-z0-9\-]*$")

README = """# Domain: {name}

Nodes for the `{name}` subject area. Same schema as the core graph (see `../../SCHEMA.md`);
the facet directory changes nothing about validation or resolution.

Start here:

1. `spa kg draft-table <table>` for each warehouse table, then fill in grain, mandatory
   filters and caveats, and `spa kg review approve <id>`.
2. Copy `../../_templates/metric.md` into `metrics/` for each metric people ask about.
3. Add `aliases` for the words people actually use, then check `spa kg resolve "<question>"`.
4. Add golden questions to `eval/golden.yaml` and run `spa eval`.
"""


def new_domain(name: str, root: Path | None = None) -> Path:
    if not _NAME.match(name):
        raise ValueError("Domain names are lowercase letters, digits and hyphens.")
    base = Path(root or KG_ROOT) / "domains" / name
    if base.exists():
        raise FileExistsError(f"{base} already exists")
    for d in DOMAIN_DIRS:
        (base / d).mkdir(parents=True)
        (base / d / ".gitkeep").touch()
    (base / "README.md").write_text(README.format(name=name), encoding="utf-8")
    return base


def draft_table_node(
    table: str, backend: Backend | None = None, domain: str | None = None, root: Path | None = None
) -> Path:
    if not re.match(r"^[A-Za-z_][\w.]*$", table):
        raise ValueError(f"Not a table name: {table!r}")
    backend = backend or get_backend()
    sql = f"SELECT * FROM {table} LIMIT 0"
    check_read_only(sql, backend.dialect)
    df = backend.query(sql)
    node_id = table.split(".")[-1].lower()
    alias = "".join(w[0] for w in node_id.split("_"))[:3] or "t"
    meta = {
        "id": node_id,
        "title": f"{node_id} (one row per ...)",
        "type": "table",
        "last_verified": dt.date.today().isoformat(),
        "related": [],
        "full_name": table,
        "alias": alias,
        "grain": "TODO: one row per <key>",
        "date_column": next((c for c in df.columns if "date" in c.lower()), "TODO"),
        "columns": {str(c): f"TODO ({t})" for c, t in df.dtypes.astype(str).items()},
        "mandatory_filters": [],
        "known_literals": {},
        "joins": [],
    }
    body = "## Purpose\n\nTODO\n\n## Caveats\n\n- TODO\n"
    prefix = f"domains/{domain}/" if domain else "core/"
    return review.stage(
        meta, body, f"{prefix}tables/{node_id}.md", "new", f"introspected from {backend.name}", root
    )
