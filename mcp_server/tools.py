"""Tool definitions and dispatch, independent of the MCP SDK so they can be tested directly."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp_server.context_pack import budget_metric_context
from mcp_server.kgstore import DIR_TO_TYPE, BaseStore
from mcp_server.staging import StagingError, stage_draft

NODE_TYPES = sorted(set(DIR_TO_TYPE.values()))


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "kg_search",
        "description": "Search knowledge graph nodes by id, title, alias and body text. "
        "Use this first when you do not know the exact node id.",
        "inputSchema": _schema(
            {
                "query": {"type": "string"},
                "type": {"type": "string", "enum": NODE_TYPES},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            ["query"],
        ),
    },
    {
        "name": "kg_get_node",
        "description": "One node's frontmatter, body (excerpt unless full=true) and edges. "
        "Accepts an id or an exact alias.",
        "inputSchema": _schema(
            {"id": {"type": "string"}, "full": {"type": "boolean", "default": False}}, ["id"]
        ),
    },
    {
        "name": "kg_get_metric_context",
        "description": "Everything needed to compute a metric in one call. Set max_chars to "
        "request a deterministic, query-aware response cap. Metric and table safety context "
        "always stays complete. Deferred nodes are listed and can be fetched with kg_get_node.",
        "inputSchema": _schema(
            {
                "metric": {"type": "string"},
                "query": {
                    "type": "string",
                    "description": "Question used to rank optional context.",
                },
                "max_chars": {
                    "type": "integer",
                    "minimum": 256,
                    "maximum": 1000000,
                    "description": "Maximum rendered JSON characters. Omit for the full response.",
                },
            },
            ["metric"],
        ),
    },
    {
        "name": "kg_neighbors",
        "description": "Nodes connected to a node, up to depth 3, optionally one relationship.",
        "inputSchema": _schema(
            {
                "id": {"type": "string"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 3, "default": 1},
                "relationship": {"type": "string"},
            },
            ["id"],
        ),
    },
    {
        "name": "kg_explain_path",
        "description": (
            "Return one deterministic shortest path between two knowledge-graph nodes. Each hop "
            "names its relationship and declaring node file. The path documents authored graph "
            "links; it does not prove runtime warehouse lineage or query execution."
        ),
        "inputSchema": _schema(
            {
                "source": {"type": "string"},
                "target": {"type": "string"},
                "max_depth": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 8,
                    "default": 6,
                },
            },
            ["source", "target"],
        ),
    },
    {
        "name": "kg_list_by_type",
        "description": "All nodes of one type.",
        "inputSchema": _schema({"type": {"type": "string", "enum": NODE_TYPES}}, ["type"]),
    },
    {
        "name": "kg_stats",
        "description": "Node and edge counts by type and relationship, plus the backend name.",
        "inputSchema": _schema({}),
    },
    {
        "name": "kg_stage_draft",
        "description": "Propose a new or changed node as a staged draft for human review. "
        "Never edits live nodes. A person approves drafts with `spa kg review`.",
        "inputSchema": _schema(
            {
                "type": {"type": "string", "enum": NODE_TYPES},
                "id": {"type": "string"},
                "fields": {"type": "object", "description": "Frontmatter besides id/type."},
                "body": {"type": "string", "description": "Markdown body with canonical headings."},
                "evidence": {"type": "string", "description": "What the proposal is based on."},
                "change_type": {"type": "string", "enum": ["new", "update", "deprecate"]},
                "target_node": {"type": "string"},
            },
            ["type", "id", "body", "evidence"],
        ),
    },
]

CYPHER_SPEC: dict[str, Any] = {
    "name": "kg_cypher",
    "description": (
        "Run a read-only Cypher query against Neo4j; results over 500 rows are rejected. "
        "Writes are rejected."
    ),
    "inputSchema": _schema({"query": {"type": "string"}, "params": {"type": "object"}}, ["query"]),
}


def available_tools(store: BaseStore) -> list[dict[str, Any]]:
    tools = [
        spec
        for spec in TOOL_SPECS
        if spec["name"] != "kg_stage_draft" or not getattr(store, "read_only", False)
    ]
    bundle_info = getattr(store, "bundle_info", None)
    if bundle_info is not None:
        tools.append(
            {
                "name": "kg_bundle_info",
                "description": "Return the verified digest and counts for the immutable knowledge bundle served by this MCP session.",
                "inputSchema": _schema({}),
            }
        )
    if hasattr(store, "cypher"):
        tools.append(CYPHER_SPEC)
    return tools


def _schema_error(spec: dict[str, Any], args: Any) -> str | None:
    """Validate JSON tool arguments before dispatching a potentially mutating call."""
    schema = spec["inputSchema"]
    if not isinstance(args, dict):
        return "arguments must be an object"

    properties = schema.get("properties", {})
    required = [key for key in schema.get("required", []) if key not in args]
    if required:
        return f"missing argument(s): {', '.join(required)}"

    if schema.get("additionalProperties") is False:
        unknown = sorted(set(args) - set(properties))
        if unknown:
            return f"unknown argument(s): {', '.join(unknown)}"

    for key, value in args.items():
        rule = properties.get(key)
        if rule is None:
            continue
        expected = rule.get("type")
        if expected == "string":
            valid_type = isinstance(value, str)
        elif expected == "integer":
            valid_type = isinstance(value, int) and not isinstance(value, bool)
        elif expected == "number":
            valid_type = isinstance(value, (int, float)) and not isinstance(value, bool)
        elif expected == "boolean":
            valid_type = isinstance(value, bool)
        elif expected == "object":
            valid_type = isinstance(value, dict)
        elif expected == "array":
            valid_type = isinstance(value, list)
        else:
            return f"tool schema for {key!r} has unsupported type {expected!r}"
        if not valid_type:
            return f"argument {key!r} must be {expected}"

        if "enum" in rule and value not in rule["enum"]:
            choices = ", ".join(repr(choice) for choice in rule["enum"])
            return f"argument {key!r} must be one of: {choices}"
        if "minimum" in rule and value < rule["minimum"]:
            return f"argument {key!r} must be at least {rule['minimum']}"
        if "maximum" in rule and value > rule["maximum"]:
            return f"argument {key!r} must be at most {rule['maximum']}"
    return None


def call_tool(store: BaseStore, name: str, args: Any, kg_root: Path) -> Any:
    """Run one tool. Expected failures come back as {"error": ...}, never as exceptions."""
    args = {} if args is None else args
    spec = next((t for t in available_tools(store) if t["name"] == name), None)
    if spec is None:
        if name == "kg_stage_draft" and getattr(store, "read_only", False):
            return {"error": "this knowledge graph is a read-only bundle snapshot"}
        return {"error": f"unknown tool {name!r}"}
    error = _schema_error(spec, args)
    if error:
        return {"error": error}
    if hasattr(store, "refresh"):
        store.refresh()
    try:
        if name == "kg_bundle_info":
            return store.bundle_info
        if name == "kg_search":
            return store.search(args["query"], args.get("type"), args.get("limit", 10))
        if name == "kg_get_node":
            return store.get_node(args["id"], bool(args.get("full", False)))
        if name == "kg_get_metric_context":
            context = store.metric_context(args["metric"])
            if "max_chars" not in args:
                return context
            if isinstance(args["max_chars"], bool) or not isinstance(args["max_chars"], int):
                return {"error": "max_chars must be an integer"}
            if args["max_chars"] > 1_000_000:
                return {"error": "max_chars must be at most 1000000"}
            return budget_metric_context(
                context, max_chars=args["max_chars"], query=args.get("query")
            )
        if name == "kg_neighbors":
            return store.neighbors(args["id"], args.get("depth", 1), args.get("relationship"))
        if name == "kg_explain_path":
            return store.explain_path(args["source"], args["target"], args.get("max_depth", 6))
        if name == "kg_list_by_type":
            return store.list_by_type(args["type"])
        if name == "kg_stats":
            return store.stats()
        if name == "kg_stage_draft":
            path = stage_draft(
                kg_root,
                args["type"],
                args["id"],
                args.get("fields"),
                args["body"],
                args["evidence"],
                change_type=args.get("change_type", "new"),
                target_node=args.get("target_node"),
                store=store,
            )
            rel = path.relative_to(kg_root).as_posix()
            return {"staged": rel, "next": f"review with: spa kg review diff {args['id']}"}
        return store.cypher(args["query"], args.get("params") or {})  # kg_cypher
    except (KeyError, ValueError, StagingError, PermissionError) as e:
        return {"error": str(e.args[0] if e.args else e)}
