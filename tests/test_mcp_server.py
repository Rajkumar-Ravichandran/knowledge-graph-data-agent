"""MCP server: markdown store queries, tool dispatch, staged-draft writes, SDK wiring, Neo4j."""

from __future__ import annotations

import datetime as dt
import json
import os
import time
from unittest.mock import patch

import pytest
import yaml
from test_tools_kgfixture import make_kg

from mcp_server import kgstore, staging, tools
from mcp_server.kgstore import (
    Edge,
    KGNode,
    MarkdownStore,
    _sql_template,
    section,
    typed_edges,
)


@pytest.fixture()
def kg(tmp_path):
    return make_kg(tmp_path / "kg")


@pytest.fixture()
def store(kg):
    return MarkdownStore(kg)


# ---------------------------------------------------------------- store


def test_loads_nodes_and_skips_scaffolding(store):
    assert "resolution_rate" in store.nodes
    assert "x" not in store.nodes  # _templates/ is skipped
    assert store.errors == []
    assert store.dangling == []


def test_typed_edges_cover_every_reference_field():
    node = KGNode(
        "p",
        "sql-pattern",
        "P",
        "core/sql-patterns/p.md",
        {"related": ["a"], "queries_tables": ["t"], "computes_metrics": ["m"]},
        "",
    )
    rels = {(e.rel, e.dst) for e in typed_edges(node)}
    assert rels == {("RELATED_TO", "a"), ("QUERIES", "t"), ("COMPUTES", "m")}
    table = KGNode("t", "table", "T", "", {"joins": [{"table": "u", "condition": "t.k = u.k"}]}, "")
    (edge,) = typed_edges(table)
    assert edge == Edge("t", "u", "JOINS", (("condition", "t.k = u.k"),))


def test_search_ranks_exact_alias_first(store):
    hits = store.search("rr")
    assert hits[0]["id"] == "resolution_rate"
    assert store.search("tickets", node_type="table")[0]["id"] == "tickets"
    assert store.search("zzzz-nothing") == []


def test_get_node_resolves_alias_and_truncates(store):
    node = store.get_node("resolution")
    assert node["id"] == "resolution_rate"
    assert {"rel": "USES_TABLE", "to": "tickets"} in node["outgoing"]
    assert any(e["from"] == "rate_by_channel" for e in node["incoming"])
    short = store.get_node("tickets", excerpt=10)
    assert short["truncated"] and short["body"].endswith("...")
    assert not store.get_node("tickets", full=True)["truncated"]


def test_get_node_unknown_raises_keyerror(store):
    with pytest.raises(KeyError, match="kg_search"):
        store.get_node("nope")


def test_metric_context_has_everything_in_one_call(store):
    ctx = store.metric_context("rr")
    assert ctx["metric"]["formula"]["numerator"].startswith("SUM(")
    assert ctx["table"]["full_name"] == "tickets"
    assert ctx["table"]["mandatory_filters"][0]["sql"] == "t.is_test = FALSE"
    assert ctx["table"]["known_literals"] == {"channel": ["phone", "chat"]}
    assert [s["id"] for s in ctx["segments"]] == ["emea"]  # reachable via the teams join
    assert [d["id"] for d in ctx["dimensions"]] == ["channel"]
    assert [p["id"] for p in ctx["sql_patterns"]] == ["rate_by_channel"]
    assert ctx["incidents"][0]["status"] == "open"
    assert "Exclude the two days." in ctx["incidents"][0]["workaround"]
    assert {f["id"] for f in ctx["findings"]} == {"old-dip", "new-rise"}
    assert any("Mix of channels" in q for q in ctx["quirks"])
    assert any("Channel values are lowercase" in q for q in ctx["quirks"])
    assert any("open data incident" in q for q in ctx["quirks"])
    sql = ctx["sql_template"]
    assert "NULLIF(COUNT(*), 0)" in sql and "t.is_test = FALSE" in sql and "FROM tickets t" in sql


@pytest.mark.parametrize(
    "date_column",
    ["t.missing_date", "x.opened_on", "t..opened_on", "t.opened_on.extra"],
)
def test_metric_context_omits_sql_template_for_invalid_date_column(kg, date_column):
    path = kg / "core/metrics/resolution_rate.md"
    path.write_text(
        path.read_text().replace("date_column: t.opened_on", f"date_column: {date_column}")
    )

    context = MarkdownStore(kg).metric_context("resolution_rate")

    assert context["sql_template"] is None


def test_metric_context_uses_declared_table_date_column_as_fallback(kg):
    path = kg / "core/metrics/resolution_rate.md"
    path.write_text(path.read_text().replace("date_column: t.opened_on\n", ""))

    context = MarkdownStore(kg).metric_context("resolution_rate")

    assert "opened_on BETWEEN :start_date AND :end_date" in context["sql_template"]


def test_metric_context_omits_sql_template_for_undeclared_table_date_fallback(kg):
    metric = kg / "core/metrics/resolution_rate.md"
    table = kg / "core/tables/tickets.md"
    metric.write_text(metric.read_text().replace("date_column: t.opened_on\n", ""))
    table.write_text(
        table.read_text().replace("date_column: opened_on", "date_column: missing_date")
    )

    context = MarkdownStore(kg).metric_context("resolution_rate")

    assert context["sql_template"] is None


def test_sql_template_accepts_list_form_declared_columns():
    metric = KGNode(
        "event_count",
        "metric",
        "Event count",
        "",
        {"numerator": "COUNT(*)", "date_column": "t.event_date"},
        "",
    )
    table = KGNode(
        "events",
        "table",
        "Events",
        "",
        {"full_name": "events", "alias": "t", "columns": ["event_date"]},
        "",
    )

    sql = _sql_template(metric, table, [])

    assert sql is not None
    assert "t.event_date BETWEEN :start_date AND :end_date" in sql


def test_metric_context_rejects_non_metric(store):
    with pytest.raises(KeyError):
        store.metric_context("tickets")


def test_explain_path_reports_reverse_edges_and_bounded_absence(store):
    reverse = store.explain_path("rr", "old-dip")
    assert reverse["found"] is True
    assert reverse["nodes"][-1]["id"] == "old-dip"
    assert reverse["hops"] == [
        {
            "from": "resolution_rate",
            "to": "old-dip",
            "relationship": "ABOUT_METRIC",
            "traversal": "reverse",
            "declared_by": "log/findings/2025-06-01-old-dip.md",
            "frontmatter_field": "metrics",
        }
    ]

    limited = store.explain_path("rr", "emea", max_depth=2)
    assert limited["found"] is False
    assert "does not prove that no real-world dependency exists" in limited["claim_limit"]
    same_node = store.explain_path("rr", "resolution")
    assert same_node["found"] is True and same_node["hop_count"] == 0
    assert [node["id"] for node in same_node["nodes"]] == ["resolution_rate"]

    for invalid_depth in (True, 0, 9, "2"):
        with pytest.raises(ValueError, match="max_depth"):
            store.explain_path("rr", "emea", max_depth=invalid_depth)


def test_metric_context_tool_keeps_legacy_full_response_and_supports_budget(store, kg):
    full = tools.call_tool(store, "kg_get_metric_context", {"metric": "rr"}, kg)
    assert "deferred" not in full
    assert full["table"]["mandatory_filters"][0]["sql"] == "t.is_test = FALSE"

    small = tools.call_tool(store, "kg_get_metric_context", {"metric": "rr", "max_chars": 256}, kg)
    assert "minimum_chars" in small
    invalid_budget = tools.call_tool(
        store, "kg_get_metric_context", {"metric": "rr", "max_chars": "6000"}, kg
    )
    assert invalid_budget["error"] == "argument 'max_chars' must be integer"

    packed = tools.call_tool(
        store,
        "kg_get_metric_context",
        {"metric": "rr", "query": "chat channel", "max_chars": small["minimum_chars"] + 700},
        kg,
    )
    assert packed["table"]["mandatory_filters"] == full["table"]["mandatory_filters"]
    assert packed["sql_template"] == full["sql_template"]
    assert packed["budget"]["used_chars"] <= packed["budget"]["max_chars"]
    included_ids = {node["id"] for node in packed["segments"]}
    deferred_ids = set(packed["deferred"]["segments"])
    assert "emea" in included_ids | deferred_ids
    if deferred_ids:
        fetched = tools.call_tool(
            store, "kg_get_node", {"id": next(iter(deferred_ids)), "full": True}, kg
        )
        assert fetched["id"] in deferred_ids


def test_neighbors_depth_and_relationship_filter(store):
    one = {n["id"] for n in store.neighbors("tickets")}
    assert {"resolution_rate", "teams", "channel", "rate_by_channel"} <= one
    assert "emea" not in one
    two = {n["id"] for n in store.neighbors("tickets", depth=2)}
    assert "emea" in two
    joins = store.neighbors("tickets", relationship="JOINS")
    assert [n["id"] for n in joins] == ["teams"]


def test_list_by_type_and_stats(store):
    assert [n["id"] for n in store.list_by_type("table")] == ["teams", "tickets"]
    with pytest.raises(KeyError):
        store.list_by_type("widget")
    stats = store.stats()
    assert stats["backend"] == "markdown"
    assert stats["by_type"]["finding"] == 2
    assert stats["by_relationship"]["JOINS"] == 1


def test_store_reloads_when_files_change(kg, store):
    path = kg / "core" / "lexicon" / "sla.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        "---\nid: sla\ntitle: SLA\ntype: lexicon\nlast_verified: 2026-01-01\nrelated: []\n"
        "term: SLA\nmeans: service level agreement\n---\nbody\n",
        encoding="utf-8",
    )
    future = time.time() + 5
    os.utime(path, (future, future))
    assert store.refresh() is True
    assert store.get("sla") is not None
    assert store.refresh() is False


def test_section_helper():
    body = "## Definition\n\nA.\n\n## Caveats\n\n- one\n- two\n"
    assert section(body, "definition") == "A."
    assert kgstore.bullets(section(body, "Caveats")) == ["one", "two"]
    assert section(body, "Missing") == ""


# ---------------------------------------------------------------- tools


def test_tool_specs_are_valid_json_schema_objects(store):
    names = {t["name"] for t in tools.available_tools(store)}
    assert {
        "kg_search",
        "kg_get_node",
        "kg_get_metric_context",
        "kg_neighbors",
        "kg_explain_path",
        "kg_list_by_type",
        "kg_stats",
        "kg_stage_draft",
    } <= names
    assert "kg_cypher" not in names  # markdown backend has no Cypher
    for spec in tools.TOOL_SPECS:
        assert spec["inputSchema"]["type"] == "object"
        assert set(spec["inputSchema"]["required"]) <= set(spec["inputSchema"]["properties"])


def test_call_tool_dispatch_and_errors(store, kg):
    assert tools.call_tool(store, "kg_search", {"query": "rr"}, kg)[0]["id"] == "resolution_rate"
    assert tools.call_tool(store, "kg_stats", {}, kg)["nodes"] == 9
    assert "missing argument" in tools.call_tool(store, "kg_get_node", {}, kg)["error"]
    assert "unknown tool" in tools.call_tool(store, "kg_drop_all", {}, kg)["error"]
    assert "no node" in tools.call_tool(store, "kg_get_node", {"id": "ghost"}, kg)["error"]
    path = tools.call_tool(
        store,
        "kg_explain_path",
        {"source": "rr", "target": "emea", "max_depth": 3},
        kg,
    )
    assert path["found"] is True
    assert [hop["relationship"] for hop in path["hops"]] == ["USES_TABLE", "JOINS", "ON_TABLE"]
    assert [hop["frontmatter_field"] for hop in path["hops"]] == ["table", "joins", "table"]
    assert path["hops"][0]["declared_by"] == "core/metrics/resolution_rate.md"
    assert "does not prove runtime warehouse lineage" in path["claim_limit"]
    assert (
        "max_depth' must be at most 8"
        in tools.call_tool(
            store,
            "kg_explain_path",
            {"source": "rr", "target": "emea", "max_depth": 9},
            kg,
        )["error"]
    )
    assert "must be one of" in tools.call_tool(store, "kg_list_by_type", {"type": "x"}, kg)["error"]
    assert json.dumps(
        tools.call_tool(store, "kg_get_metric_context", {"metric": "rr"}, kg), default=str
    )


def test_call_tool_enforces_schema_before_dispatch(store, kg, monkeypatch):
    def unexpected_search(*_args, **_kwargs):
        raise AssertionError("invalid arguments reached the store")

    monkeypatch.setattr(store, "search", unexpected_search)
    cases = [
        (None, "missing argument(s): query"),
        (["query"], "arguments must be an object"),
        ({"query": "rr", "extra": True}, "unknown argument(s): extra"),
        ({"query": "rr", "limit": True}, "argument 'limit' must be integer"),
        ({"query": "rr", "limit": 51}, "argument 'limit' must be at most 50"),
        ({"query": "rr", "limit": 0}, "argument 'limit' must be at least 1"),
        ({"query": "rr", "type": "widget"}, "argument 'type' must be one of:"),
    ]
    for args, expected in cases:
        result = tools.call_tool(store, "kg_search", args, kg)
        assert expected in result["error"]


def test_call_tool_rejects_malformed_staging_before_writing(store, kg):
    result = tools.call_tool(
        store,
        "kg_stage_draft",
        {
            "type": "lexicon",
            "id": "unsafe-shape",
            "fields": "title: injected",
            "body": "Example.",
            "evidence": "synthetic test",
        },
        kg,
    )
    assert result == {"error": "argument 'fields' must be object"}
    assert not (kg / "_staged" / "lexicon" / "unsafe-shape.md").exists()


# ---------------------------------------------------------------- staging


def _stage(store, kg, **kw):
    args = {
        "type": "lexicon",
        "id": "aht",
        "fields": {"title": "AHT", "term": "AHT", "means": "average handle time"},
        "body": "AHT means average handle time.",
        "evidence": "glossary review",
    }
    args.update(kw)
    return tools.call_tool(store, "kg_stage_draft", args, kg)


def test_stage_draft_writes_only_under_staged(store, kg):
    result = _stage(store, kg)
    assert result["staged"] == "_staged/lexicon/aht.md"
    text = (kg / result["staged"]).read_text()
    meta = yaml.safe_load(text.split("---")[1])
    assert meta["type"] == "lexicon" and meta["related"] == []
    assert meta["staging"]["change_type"] == "new"
    assert meta["staging"]["target_node"] == "core/lexicon/aht.md"
    assert not (kg / "core" / "lexicon" / "aht.md").exists()
    assert result["next"] == "review with: spa kg review diff aht"  # `show` is not a command


def test_stage_draft_write_failure_leaves_no_partial_file_and_can_retry(store, kg, monkeypatch):
    real_fdopen = staging.os.fdopen

    class FailingWriter:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def write(self, text):
            self.stream.write(text[:12])
            self.stream.flush()
            raise OSError("simulated disk write failure")

    def fail_after_partial_write(fd, *args, **kwargs):
        return FailingWriter(real_fdopen(fd, *args, **kwargs))

    node_id = "retry_after_write_failure"
    draft_dir = kg / "_staged" / "lexicon"
    with monkeypatch.context() as patch:
        patch.setattr(staging.os, "fdopen", fail_after_partial_write)
        failed = _stage(store, kg, id=node_id)

    assert "error" in failed and "simulated disk write failure" in failed["error"]
    assert not (draft_dir / f"{node_id}.md").exists()
    assert not list(draft_dir.glob(f".{node_id}.*.tmp"))

    retried = _stage(store, kg, id=node_id)
    assert retried["staged"] == f"_staged/lexicon/{node_id}.md"


@pytest.mark.parametrize("link_at", ["root", "type", "draft"])
def test_stage_draft_refuses_symlinks_that_escape_kg(store, kg, tmp_path, link_at):
    outside = tmp_path / "outside"
    outside.mkdir()
    staged = kg / "_staged"
    type_dir = staged / "lexicon"
    node_id = "escape_probe"
    if link_at == "root":
        staged.rename(kg / "_staged_saved")
        staged.symlink_to(outside, target_is_directory=True)
    elif link_at == "type":
        if type_dir.exists():
            type_dir.rename(staged / "lexicon_saved")
        type_dir.symlink_to(outside, target_is_directory=True)
    else:
        type_dir.mkdir(exist_ok=True)
        (type_dir / f"{node_id}.md").symlink_to(outside / f"{node_id}.md")

    result = _stage(store, kg, id=node_id)

    assert "error" in result
    assert not (outside / f"{node_id}.md").exists()


def test_stage_draft_rejects_ids_with_trailing_newline(store, kg):
    result = _stage(store, kg, id="aht\n")

    assert "id must be" in result["error"]
    assert not (kg / "_staged" / "lexicon" / "aht\n.md").exists()


def test_stage_draft_rejects_symlink_inserted_before_directory_open(
    store, kg, tmp_path, monkeypatch
):
    import mcp_server.staging as staging

    outside = tmp_path / "outside"
    outside.mkdir()
    original_open_directory = staging._open_staging_directory
    fresh_kg = tmp_path / "fresh-kg"
    fresh_kg.mkdir()

    def replace_then_open(parent_fd, name):
        if name == "_staged":
            root = fresh_kg / "_staged"
            root.symlink_to(outside, target_is_directory=True)
        return original_open_directory(parent_fd, name)

    monkeypatch.setattr(staging, "_open_staging_directory", replace_then_open)

    with pytest.raises(staging.StagingError, match="cannot safely access staging directory"):
        staging.stage_draft(fresh_kg, "lexicon", "race_probe", {}, "body", "test evidence")

    assert not (outside / "lexicon" / "race_probe.md").exists()


def test_stage_draft_round_trips_through_core_review(store, kg):
    from spa.kg import review

    _stage(store, kg)
    draft = review.find_draft("aht", kg)
    assert review.check_draft(draft, kg) == []


def test_stage_draft_guards(store, kg):
    assert "already exists" in _stage(store, kg, id="tickets", type="table")["error"]
    assert "does not exist" in _stage(store, kg, change_type="update")["error"]
    assert "relative .md path" in _stage(store, kg, target_node="../../etc/x.md")["error"]
    assert "not under a lexicon" in _stage(store, kg, target_node="core/metrics/aht.md")["error"]
    assert "may not set" in _stage(store, kg, fields={"staging": {}})["error"]
    assert "id must be" in _stage(store, kg, id="Bad Id")["error"]
    assert "evidence" in _stage(store, kg, evidence="  ")["error"]
    _stage(store, kg)
    assert "already exists" in _stage(store, kg)["error"]


def test_stage_update_defaults_to_live_path(store, kg):
    path = staging.stage_draft(
        kg,
        "metric",
        "resolution_rate",
        {"title": "Resolution rate v2"},
        "body",
        "audit",
        change_type="update",
        store=store,
        today=dt.date(2026, 1, 1),
    )
    text = path.read_text()
    assert "&id" not in text  # no YAML anchors when dates repeat
    meta = yaml.safe_load(text.split("---")[1])
    assert meta["staging"]["target_node"] == "core/metrics/resolution_rate.md"
    assert str(meta["staging"]["proposed"]) == "2026-01-01"


# ---------------------------------------------------------------- SDK wiring


def test_build_server_registers_every_tool(store, kg):
    from mcp_server import server as srv

    registered = {}

    class FakeSDK:
        def __init__(self, name):
            self.name = name

        def tool(self, name, description):
            def deco(fn):
                registered[name] = (fn, description)
                return fn

            return deco

    srv_cls = srv._sdk_server_class
    srv._sdk_server_class = lambda: FakeSDK
    try:
        srv.build_server(store, kg)
        assert set(registered) == {t["name"] for t in tools.available_tools(store)}
        out = json.loads(registered["kg_get_metric_context"][0](metric="rr"))
        assert out["metric"]["id"] == "resolution_rate"
        bounded = json.loads(
            registered["kg_get_metric_context"][0](
                metric="rr", query="customer support channels", max_chars=100000
            )
        )
        assert bounded["budget"]["max_chars"] == 100000
        assert bounded["budget"]["query_aware"] is True
        assert (
            json.loads(registered["kg_search"][0](query="rr", type=None))[0]["id"]
            == "resolution_rate"
        )
        path = json.loads(
            registered["kg_explain_path"][0](source="resolution_rate", target="tickets")
        )
        assert path["found"] is True

        store.read_only = True
        registered.clear()
        srv.build_server(store, kg)
        assert "kg_stage_draft" not in registered
        assert set(registered) == {t["name"] for t in tools.available_tools(store)}
    finally:
        srv._sdk_server_class = srv_cls


def test_real_sdk_server_builds(store, kg):
    pytest.importorskip("mcp")
    from mcp_server.server import build_server

    assert build_server(store, kg) is not None


def test_list_tools_cli_needs_no_sdk(capsys):
    from mcp_server.server import main

    assert main(["--list-tools"]) == 0
    assert "kg_get_metric_context" in capsys.readouterr().out
    assert main(["--list-tools", "--read-only"]) == 0
    readonly_tools = json.loads(capsys.readouterr().out)
    assert "kg_stage_draft" not in {tool["name"] for tool in readonly_tools}


def test_read_only_cli_mode_hides_draft_tool_and_rejects_writes(store, kg):
    from mcp_server import server

    with (
        patch.object(server, "make_store", return_value=store),
        patch.object(server, "build_server") as build_server,
    ):
        build_server.return_value.run.return_value = None
        assert server.main(["--read-only", "--kg-root", str(kg)]) == 0

    assert store.read_only is True
    assert "kg_stage_draft" not in {item["name"] for item in tools.available_tools(store)}
    result = tools.call_tool(
        store,
        "kg_stage_draft",
        {"type": "finding", "id": "blocked", "body": "draft", "evidence": "test"},
        kg,
    )
    assert result == {"error": "this knowledge graph is read-only"}


def test_verified_bundle_store_is_read_only_and_exposes_digest(kg, tmp_path):
    from mcp_server.server import BundleStore
    from spa.kg.bundle import pack_knowledge_graph
    from spa.kg.index import write_index

    write_index(kg)
    bundle = tmp_path / "snapshot.spakg"
    packed = pack_knowledge_graph(kg, bundle)
    store = BundleStore(bundle)
    try:
        names = {spec["name"] for spec in tools.available_tools(store)}
        assert "kg_stage_draft" not in names
        assert "kg_bundle_info" in names
        assert store.bundle_info["content_root_sha256"] == packed["content_root_sha256"]
        assert tools.call_tool(store, "kg_bundle_info", {}, store.root)["status"] == "verified"
        assert tools.call_tool(
            store,
            "kg_stage_draft",
            {"type": "finding", "id": "new_finding", "body": "draft", "evidence": "test"},
            store.root,
        ) == {"error": "this knowledge graph is read-only"}
        assert store.search("resolution rate")[0]["id"] == "resolution_rate"
    finally:
        store.close()


def test_verified_bundle_store_rejects_tampering_and_symlinks(kg, tmp_path):
    from mcp_server.server import BundleStore
    from spa.errors import SpaError
    from spa.kg.bundle import pack_knowledge_graph
    from spa.kg.index import write_index

    write_index(kg)
    bundle = tmp_path / "snapshot.spakg"
    pack_knowledge_graph(kg, bundle)
    link = tmp_path / "link.spakg"
    link.symlink_to(bundle)
    with pytest.raises(SpaError, match="symlink"):
        BundleStore(link)
    tampered = tmp_path / "tampered.spakg"
    tampered.write_bytes(bundle.read_bytes()[:-10])
    with pytest.raises(SpaError, match="invalid knowledge bundle"):
        BundleStore(tampered)


# ---------------------------------------------------------------- Neo4j (fake driver)


class FakeResult(list):
    def __init__(self, rows, query_type):
        super().__init__(rows)
        self.query_type = query_type

    def consume(self):
        return self


class FakeSession:
    def __init__(self, driver):
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query, **params):
        self.driver.calls.append((query, params))
        if query.startswith("EXPLAIN "):
            return FakeResult([], self.driver.plan_type)
        return FakeResult(self.driver.respond(query, params), None)

    def execute_read(self, work):
        return work(self)


class FakeDriver:
    def __init__(self, store: MarkdownStore | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.store = store
        self.plan_type = "r"

    def session(self, database=None):
        return FakeSession(self)

    def close(self):
        pass

    def _props(self, n: KGNode) -> dict:
        from mcp_server.migrate_kg import node_props

        return node_props(n)

    def respond(self, query, params):
        s = self.store
        if s is None:
            return []
        if "MATCH (n:KGNode {id: $id}) RETURN" in query:
            n = s.get(params["id"])
            return [{"n": self._props(n)}] if n else []
        if "MATCH (n:KGNode {type: $t})" in query:
            return [{"n": self._props(n)} for n in s.of_type(params["t"])]
        if "-[r]-(b:KGNode)" in query:
            out, inc = s.edges_of(params["id"])
            return [
                {
                    "src": e.src,
                    "dst": e.dst,
                    "rel": e.rel,
                    "condition": dict(e.props).get("condition"),
                }
                for e in out + inc
            ]
        if "any(term IN $terms" in query or query.startswith("MATCH (n:KGNode) RETURN"):
            return [{"n": self._props(n)} for n in s.all_nodes()]
        if "KgMeta" in query:
            return [{"t": "2026-01-01T00:00:00+00:00"}]
        return [{"ok": 1}]


def test_neo4j_store_matches_markdown_store(store):
    from mcp_server.neo4j_store import Neo4jStore

    neo = Neo4jStore(driver=FakeDriver(store))
    assert neo.metric_context("rr") == store.metric_context("rr")
    assert neo.search("rr")[0]["id"] == "resolution_rate"
    assert neo.get_node("tickets")["outgoing"] == store.get_node("tickets")["outgoing"]
    assert neo.explain_path("rr", "emea", max_depth=3) == store.explain_path(
        "rr", "emea", max_depth=3
    )
    assert neo.migrated_at().startswith("2026-01-01")
    assert "kg_cypher" in {t["name"] for t in tools.available_tools(neo)}


def test_cypher_tool_is_read_only(store, kg):
    from mcp_server.neo4j_store import Neo4jStore, is_read_only_cypher

    assert is_read_only_cypher("MATCH (n) RETURN n.title")
    assert is_read_only_cypher("MATCH (n) WHERE n.body CONTAINS 'CREATE' RETURN n")
    for q in (
        "CREATE (n)",
        "MATCH (n) DETACH DELETE n",
        "MATCH (n) SET n.x = 1",
        "MERGE (a)",
        "CALL dbms.security.listUsers()",
        "LOAD CSV FROM 'x' AS r RETURN r",
    ):
        assert not is_read_only_cypher(q), q
    neo = Neo4jStore(driver=FakeDriver(store))
    assert (
        "read-only"
        in tools.call_tool(neo, "kg_cypher", {"query": "MATCH (n) DELETE n"}, kg)["error"]
    )
    assert tools.call_tool(neo, "kg_cypher", {"query": "RETURN 1 AS ok"}, kg) == [{"ok": 1}]


def test_neo4j_settings_required(monkeypatch):
    from mcp_server import neo4j_store

    for k in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(neo4j_store.Neo4jNotConfigured, match="NEO4J_URI"):
        neo4j_store.neo4j_settings()


def test_migration_plan_and_writes(kg):
    from mcp_server import migrate_kg

    plan = migrate_kg.plan_migration(kg)
    assert len(plan.nodes) == 9 and not plan.dangling
    assert plan.counts_by_type()["table"] == 2
    assert migrate_kg.label_for("sql-pattern") == "SqlPattern"
    driver = FakeDriver()
    out = migrate_kg.migrate(driver, plan, clean=True)
    assert out["nodes"] == 9 and out["edges"] == len(plan.edges)
    queries = [q for q, _ in driver.calls]
    assert any("DETACH DELETE n" in q and "WHERE" not in q for q in queries)  # clean
    assert any("SET n = row" in q for q in queries)  # properties replaced wholesale
    assert any("WHERE NOT n.id IN $ids" in q for q in queries)  # removed nodes deleted
    assert any("MERGE (a)-[r:JOINS]->(b)" in q for q in queries)
    assert any("KgMeta" in q for q in queries)


def test_migrate_dry_run_cli(kg, capsys):
    from mcp_server import migrate_kg

    assert migrate_kg.main(["--kg-root", str(kg), "--dry-run"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["nodes"] == 9 and out["dangling"] == []


def test_migrate_without_settings_exits_2(kg, monkeypatch, capsys):
    from mcp_server import migrate_kg, validate_migration

    monkeypatch.delenv("NEO4J_URI", raising=False)
    assert migrate_kg.main(["--kg-root", str(kg)]) == 2
    assert validate_migration.main(["--kg-root", str(kg)]) == 2


def test_validate_migration_compare():
    from mcp_server.validate_migration import compare

    assert compare({"metric": 2}, {"metric": 2}) == []
    assert compare({"metric": 2}, {"metric": 1, "table": 1}) == [
        "metric: expected 2, found 1",
        "table: expected 0, found 1",
    ]


def test_status_reports_freshness(kg):
    from mcp_server import migrate_kg

    class StatusDriver(FakeDriver):
        def respond(self, query, params):
            return [{"migrated_at": "2000-01-01T00:00:00Z", "node_count": 9, "schema_version": 1}]

    status = migrate_kg.status(StatusDriver(), kg)
    assert status["node_count"] == 9 and status["freshness"] == "stale"


def test_stage_draft_rejects_sql_injection_in_table_fields(store, kg):
    base = {
        "title": "Evil",
        "alias": "e",
        "grain": "one row",
        "date_column": "d",
        "columns": {"d": "date"},
    }
    cases = [
        {"full_name": "contacts; COPY (SELECT 1) TO '/tmp/x'; SELECT 1"},
        {"full_name": "evil", "date_column": "d) FROM x; --"},
        {"full_name": "evil", "mandatory_filters": [{"column": "d", "sql": "1=1; DROP TABLE x"}]},
        {"full_name": "evil", "columns": {"d; DROP": "x"}},
    ]
    for extra in cases:
        result = _stage(store, kg, type="table", id="evil", fields={**base, **extra})
        assert "unsafe SQL fields" in result["error"], extra
    assert not (kg / "_staged" / "tables" / "evil.md").exists()


def test_approve_refuses_hand_edited_hostile_draft(store, kg):
    from spa.kg import review

    fields = {
        "title": "Evil",
        "full_name": "evil",
        "alias": "e",
        "grain": "one row",
        "date_column": "d",
        "columns": {"d": "date"},
    }
    path = kg / _stage(store, kg, type="table", id="evil", fields=fields)["staged"]
    path.write_text(path.read_text().replace("full_name: evil", "full_name: 'evil; SELECT 1'"))
    with pytest.raises(ValueError, match="full_name"):
        review.approve("evil", kg)
    assert not (kg / "core" / "tables" / "evil.md").exists()


def test_stage_draft_never_replaces_an_existing_draft(store, kg):
    first = (kg / _stage(store, kg)["staged"]).read_text()
    result = _stage(store, kg, body="replaced", evidence="someone else")
    assert "already exists" in result["error"]
    assert (kg / "_staged" / "lexicon" / "aht.md").read_text() == first
    assert "overwrite" not in json.dumps(tools.TOOL_SPECS)


CYPHER_BYPASSES = [
    "MATCH (n) // it's a comment\nDETACH DELETE n",
    "MATCH (n) /* ' */ SET n.x = 1",
    "CALL `apoc`.`create`.`node`(['X'], {})",
    "CALL apoc . periodic . iterate('MATCH (n) RETURN n', 'DELETE n', {})",
    "CALL APOC.cypher.runWrite('CREATE (n)', {})",
    "RETURN apoc.cypher.runFirstColumnSingle('MATCH (n) DELETE n RETURN 1', {})",
    "MATCH (n) CALL { WITH n DETACH DELETE n } IN TRANSACTIONS",
    "MATCH (n) CALL { WITH n RETURN n } IN TRANSACTIONS OF 10 ROWS RETURN n",
    "SHOW USERS",
    "TERMINATE TRANSACTIONS 'neo4j-transaction-1'",
    "CALL dbms.killQueries(['q'])",
    "CALL db.createLabel('X')",
    "CALL `db`.`index`.fulltext.createNodeIndex('x', ['X'], ['y'])",
    "GRANT ROLE admin TO bob",
    "USE system SHOW DATABASES",
    "CALL gds.graph.drop('g')",
]


@pytest.mark.parametrize("query", CYPHER_BYPASSES)
def test_cypher_bypasses_are_refused_statically(query):
    from mcp_server.neo4j_store import is_read_only_cypher

    assert not is_read_only_cypher(query)


def test_cypher_allows_reads_and_schema_introspection():
    from mcp_server.neo4j_store import is_read_only_cypher

    for q in (
        "MATCH (n:`CREATE`) RETURN n.title // labels named like clauses are fine",
        "MATCH (n) WHERE n.title STARTS WITH 'Res' RETURN n.id",
        "CALL db.labels()",
        "MATCH (n) CALL { WITH n RETURN count(*) AS c } RETURN c",
    ):
        assert is_read_only_cypher(q), q


def test_cypher_requires_neo4j_to_plan_a_read(store, kg):
    from mcp_server.neo4j_store import Neo4jStore

    driver = FakeDriver(store)
    neo = Neo4jStore(driver=driver)
    driver.plan_type = "rw"  # a write the static check could not see
    result = tools.call_tool(neo, "kg_cypher", {"query": "RETURN 1 AS ok"}, kg)
    assert "plans this query as type 'rw'" in result["error"]
    assert [q for q, _ in driver.calls if q == "RETURN 1 AS ok"] == []  # never executed
    driver.plan_type = "r"
    assert tools.call_tool(neo, "kg_cypher", {"query": "RETURN 1 AS ok"}, kg) == [{"ok": 1}]


def test_cypher_stops_consuming_rows_at_the_result_limit():
    from mcp_server.neo4j_store import MAX_CYPHER_ROWS, Neo4jStore

    class StreamingDriver(FakeDriver):
        def __init__(self):
            super().__init__()
            self.rows_yielded = 0

        def session(self, database=None):
            driver = self

            class StreamingSession(FakeSession):
                def run(self, query, **params):
                    driver.calls.append((query, params))
                    if query.startswith("EXPLAIN "):
                        return FakeResult([], driver.plan_type)

                    def rows():
                        for index in range(MAX_CYPHER_ROWS + 100):
                            driver.rows_yielded += 1
                            yield {"index": index}

                    return rows()

            return StreamingSession(self)

    driver = StreamingDriver()
    with pytest.raises(ValueError, match=f"exceeds the {MAX_CYPHER_ROWS}-row limit"):
        Neo4jStore(driver=driver).cypher("MATCH (n) RETURN n")

    assert driver.rows_yielded == MAX_CYPHER_ROWS + 1
