"""Scaffolding for building a new solution on the template.

- `new_domain` creates `knowledge_graph/domains/<name>/` with the typed directories and a
  README, so a new subject area gets the same validation, resolver and contract for free.
- `draft_table_node` introspects a warehouse table and stages a `table` node for review:
  columns come from the warehouse; grain, filters and caveats are left for a person to fill.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import BaseHandler, Request, build_opener

from spa.kg import review
from spa.paths import KG_ROOT
from spa.sql.backends import Backend, get_backend
from spa.sql.guard import check_read_only

DOMAIN_DIRS = ("metrics", "tables", "segments", "dimensions", "sql-patterns", "lexicon")
_NAME = re.compile(r"^[a-z][a-z0-9\-]*$")
_UC_TABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*){2}$")
_UC_BASE_URL = "http://127.0.0.1:8080/api/2.1/unity-catalog"
_UC_RESPONSE_LIMIT = 1_048_576
_UC_API_PATH = "/api/2.1/unity-catalog"
_UC_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


class _NoRedirect(BaseHandler):
    """Do not forward Unity Catalog requests to an unverified redirect target."""

    @staticmethod
    def redirect_request(*_args, **_kwargs):
        return None


def _open_unity_catalog(request: Request, timeout: float):
    return build_opener(_NoRedirect()).open(request, timeout=timeout)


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


def draft_unity_catalog_table(
    full_name: str,
    *,
    base_url: str = _UC_BASE_URL,
    allow_remote: bool = False,
    domain: str | None = None,
    root: Path | None = None,
) -> Path:
    """Stage a Unity Catalog table definition from its read-only REST metadata."""
    if not isinstance(full_name, str) or not _UC_TABLE.fullmatch(full_name):
        raise ValueError("Unity Catalog table name must use catalog.schema.table identifiers")
    if not isinstance(base_url, str):
        raise ValueError("Unity Catalog base URL must be an HTTP or HTTPS URL")
    parsed = urlsplit(base_url)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Unity Catalog base URL has an invalid port") from None
    hostname = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/")
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or path not in {"", _UC_API_PATH}
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError(
            "Unity Catalog base URL must be an HTTP or HTTPS origin or the Unity Catalog API path, without credentials"
        )
    is_loopback = hostname in _UC_LOOPBACK_HOSTS
    if not is_loopback and not allow_remote:
        raise ValueError("Remote Unity Catalog URLs require --allow-remote")
    if not is_loopback and parsed.scheme != "https":
        raise ValueError("Remote Unity Catalog URLs must use HTTPS")
    endpoint = base_url.rstrip("/")
    if path == "":
        endpoint += "/api/2.1/unity-catalog"
    url = f"{endpoint}/tables/{quote(full_name, safe='')}"
    request = Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with _open_unity_catalog(request, timeout=5) as response:
            raw = response.read(_UC_RESPONSE_LIMIT + 1)
    except HTTPError as error:
        if error.code in {301, 302, 303, 307, 308}:
            raise ValueError(
                "Unity Catalog redirected the request; redirects are not allowed"
            ) from None
        raise ValueError(f"Unity Catalog returned HTTP {error.code}") from None
    except (URLError, TimeoutError, OSError):
        raise ValueError("Could not read table metadata from Unity Catalog") from None
    if len(raw) > _UC_RESPONSE_LIMIT:
        raise ValueError("Unity Catalog table metadata exceeds the 1 MiB response limit")
    try:
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_object)
    except (UnicodeError, json.JSONDecodeError, ValueError):
        raise ValueError("Unity Catalog returned invalid or duplicate-key JSON") from None
    if not isinstance(payload, dict):
        raise ValueError("Unity Catalog table response must be a JSON object")
    returned_name = payload.get("full_name")
    if returned_name is not None and returned_name != full_name:
        raise ValueError("Unity Catalog returned metadata for a different table")
    raw_columns = payload.get("columns")
    if not isinstance(raw_columns, list) or not raw_columns:
        raise ValueError("Unity Catalog table response must contain a non-empty columns array")

    columns: dict[str, str] = {}
    for column in raw_columns:
        if not isinstance(column, dict):
            raise ValueError("Unity Catalog table columns must be JSON objects")
        name = column.get("name")
        type_text = column.get("type_text") or column.get("type_name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("Unity Catalog returned an unsupported column name")
        if name in columns:
            raise ValueError(f"Unity Catalog returned duplicate column {name!r}")
        if not isinstance(type_text, str) or not type_text.strip():
            raise ValueError(f"Unity Catalog did not provide a type for column {name!r}")
        comment = column.get("comment")
        description = comment.strip() if isinstance(comment, str) and comment.strip() else "TODO"
        columns[name] = f"{description} (Unity Catalog type: {type_text.strip()})"

    node_id = full_name.rsplit(".", 1)[-1].lower()
    alias = "".join(word[0] for word in node_id.split("_"))[:3] or "t"
    meta = {
        "id": node_id,
        "title": f"{node_id} (one row per ...)",
        "type": "table",
        "last_verified": dt.date.today().isoformat(),
        "related": [],
        "full_name": full_name,
        "alias": alias,
        "grain": "TODO: one row per <key>",
        "date_column": "TODO",
        "columns": columns,
        "mandatory_filters": [],
        "known_literals": {},
        "joins": [],
    }
    comment = payload.get("comment")
    purpose = comment.strip() if isinstance(comment, str) and comment.strip() else "TODO"
    body = f"## Purpose\n\n{purpose}\n\n## Caveats\n\n- TODO\n"
    prefix = f"domains/{domain}/" if domain else "core/"
    return review.stage(
        meta,
        body,
        f"{prefix}tables/{node_id}.md",
        "new",
        "read-only Unity Catalog table metadata",
        root,
    )


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result
