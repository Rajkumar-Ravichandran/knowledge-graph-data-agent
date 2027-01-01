"""MCP server exposing the knowledge graph as tools.

    python -m mcp_server                       # markdown backend (default), stdio transport
    python -m mcp_server --backend neo4j       # needs `pip install neo4j` + NEO4J_* env vars
    python -m mcp_server --list-tools          # print tool specs and exit (no SDK needed)

Works with the MCP Python SDK 1.x (`FastMCP`) and 2.x (`MCPServer`). Tool logic lives in
`tools.py`; this module only adapts it to the SDK.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import stat
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from mcp_server.kgstore import BaseStore, MarkdownStore, default_kg_root
from mcp_server.tools import TOOL_SPECS, available_tools, call_tool
from spa.errors import SpaError
from spa.kg.bundle import MAX_ARCHIVE_BYTES, verify_knowledge_bundle

SERVER_NAME = "spa-kg"
log = logging.getLogger(SERVER_NAME)


class BundleStore(MarkdownStore):
    """Read-only MCP view of one verified, immutable knowledge bundle."""

    read_only = True

    def __init__(self, bundle_path: Path):
        self._temporary = tempfile.TemporaryDirectory(prefix="spa-kg-mcp-bundle-")
        try:
            self._load_bundle(bundle_path)
        except Exception:
            self._temporary.cleanup()
            raise

    def _load_bundle(self, bundle_path: Path) -> None:
        root = Path(self._temporary.name)
        copied_bundle = root / "source.spakg"
        source = Path(bundle_path).expanduser()
        try:
            fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError as exc:
            raise SpaError("bundle path must be a regular file, not a symlink") from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise SpaError("bundle path must be a regular file")
            if not info.st_size or info.st_size > MAX_ARCHIVE_BYTES:
                raise SpaError("bundle file is empty or above the compressed size limit")
            with os.fdopen(os.dup(fd), "rb") as stream:
                payload = stream.read(MAX_ARCHIVE_BYTES + 1)
            if len(payload) > MAX_ARCHIVE_BYTES:
                raise SpaError("bundle file is above the compressed size limit")
            copied_bundle.write_bytes(payload)
        finally:
            os.close(fd)
        self.bundle_info = verify_knowledge_bundle(copied_bundle)
        graph_root = root / "knowledge_graph"
        graph_root.mkdir()
        with zipfile.ZipFile(copied_bundle) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            for entry in manifest["files"]:
                relative = entry["path"]
                destination = graph_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.read(f"knowledge_graph/{relative}"))
        copied_bundle.unlink()
        self.root = graph_root
        super().__init__(graph_root)

    def close(self) -> None:
        self._temporary.cleanup()


def _sdk_server_class():
    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        pass
    try:
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError as e:
        raise SystemExit("The MCP server needs the MCP SDK: pip install mcp") from e


def make_store(backend: str, kg_root: Path) -> BaseStore:
    if backend == "neo4j":
        from mcp_server.neo4j_store import Neo4jStore

        return Neo4jStore()
    return MarkdownStore(kg_root)


def build_server(store: BaseStore, kg_root: Path):
    """An SDK server with one registered function per tool spec."""
    server = _sdk_server_class()(SERVER_NAME)
    descriptions = {t["name"]: t["description"] for t in available_tools(store)}

    def run(name: str, **args: Any) -> str:
        args = {k: v for k, v in args.items() if v is not None}
        return json.dumps(call_tool(store, name, args, kg_root), indent=1, default=str)

    def register(fn):
        return server.tool(name=fn.__name__, description=descriptions[fn.__name__])(fn)

    @register
    def kg_search(query: str, type: str | None = None, limit: int = 10) -> str:
        return run("kg_search", query=query, type=type, limit=limit)

    @register
    def kg_get_node(id: str, full: bool = False) -> str:
        return run("kg_get_node", id=id, full=full)

    @register
    def kg_get_metric_context(
        metric: str, query: str | None = None, max_chars: int | None = None
    ) -> str:
        return run("kg_get_metric_context", metric=metric, query=query, max_chars=max_chars)

    @register
    def kg_neighbors(id: str, depth: int = 1, relationship: str | None = None) -> str:
        return run("kg_neighbors", id=id, depth=depth, relationship=relationship)

    @register
    def kg_explain_path(source: str, target: str, max_depth: int = 6) -> str:
        return run("kg_explain_path", source=source, target=target, max_depth=max_depth)

    @register
    def kg_list_by_type(type: str) -> str:
        return run("kg_list_by_type", type=type)

    @register
    def kg_stats() -> str:
        return run("kg_stats")

    if "kg_bundle_info" in descriptions:

        @register
        def kg_bundle_info() -> str:
            return run("kg_bundle_info")

    if "kg_stage_draft" in descriptions:

        @register
        def kg_stage_draft(
            type: str,
            id: str,
            body: str,
            evidence: str,
            fields: dict[str, Any] | None = None,
            change_type: str = "new",
            target_node: str | None = None,
        ) -> str:
            return run(
                "kg_stage_draft",
                type=type,
                id=id,
                body=body,
                evidence=evidence,
                fields=fields,
                change_type=change_type,
                target_node=target_node,
            )

    if "kg_cypher" in descriptions:

        @register
        def kg_cypher(query: str, params: dict[str, Any] | None = None) -> str:
            return run("kg_cypher", query=query, params=params)

    return server


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m mcp_server", description=__doc__.split("\n")[0])
    ap.add_argument("--backend", choices=["markdown", "neo4j"], default="markdown")
    ap.add_argument(
        "--bundle", type=Path, default=None, help="serve one verified bundle as read-only"
    )
    ap.add_argument(
        "--kg-root", type=Path, default=None, help="default: $SPA_KG_ROOT or ./knowledge_graph"
    )
    ap.add_argument(
        "--read-only",
        action="store_true",
        help="hide draft-writing tools and reject draft writes for this session",
    )
    ap.add_argument("--list-tools", action="store_true", help="print tool specs as JSON and exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(name)s %(message)s")

    if args.bundle and args.backend != "markdown":
        ap.error("--bundle cannot be combined with --backend neo4j")
    if args.list_tools:
        listed = [
            spec for spec in TOOL_SPECS if not args.read_only or spec["name"] != "kg_stage_draft"
        ]
        print(json.dumps(listed, indent=1))
        return 0
    if args.bundle:
        store = BundleStore(args.bundle)
        kg_root = store.root
        log.info(
            "serving verified bundle %s over read-only MCP",
            store.bundle_info["content_root_sha256"],
        )
    else:
        kg_root = Path(args.kg_root or default_kg_root())
        store = make_store(args.backend, kg_root)
        if args.read_only:
            store.read_only = True
        log.info(
            "serving %s backend over %s%s",
            store.backend,
            kg_root,
            " (read-only)" if args.read_only else "",
        )
    try:
        build_server(store, kg_root).run("stdio")
    finally:
        if isinstance(store, BundleStore):
            store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
