"""graph/build_graph.py and graph/visualize.py."""

from __future__ import annotations

import json

import pytest
from test_tools_kgfixture import make_kg

nx = pytest.importorskip("networkx")

from graph import build_graph, visualize  # noqa: E402


@pytest.fixture()
def kg(tmp_path):
    return make_kg(tmp_path / "kg")


def test_build_graph_nodes_edges_and_dangling(kg):
    (kg / "core" / "segments" / "emea.md").write_text(
        (kg / "core" / "segments" / "emea.md")
        .read_text()
        .replace("related: []", "related: [ghost]")
    )
    g = build_graph.build_graph(kg)
    assert g.number_of_nodes() == 9
    assert g.nodes["tickets"]["type"] == "table"
    assert g.has_edge("resolution_rate", "tickets", key="USES_TABLE")
    assert g.edges["tickets", "teams", "JOINS"]["condition"] == "t.team_id = tm.team_id"
    assert ("emea", "RELATED_TO", "ghost") in g.graph["dangling"]
    summary = build_graph.summarize(g)
    assert summary["by_type"]["finding"] == 2
    assert summary["dangling"] == ["emea -RELATED_TO-> ghost"]
    assert summary["hubs"][0]["id"] == "resolution_rate"


def test_build_graph_cli_writes_node_link_json(kg, tmp_path, capsys):
    out = tmp_path / "g.json"
    assert build_graph.main(["--kg-root", str(kg), "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert {n["id"] for n in data["nodes"]} >= {"tickets", "teams"}
    edge_key = "links" if "links" in data else "edges"
    join = next(
        edge for edge in data[edge_key] if edge["source"] == "tickets" and edge["target"] == "teams"
    )
    assert join["rel"] == "JOINS"
    assert join["condition"] == "t.team_id = tm.team_id"
    assert '"nodes": 9' in capsys.readouterr().out


def test_visualize_is_self_contained(kg, tmp_path):
    out = tmp_path / "g.html"
    assert visualize.main(["--kg-root", str(kg), "--out", str(out), "--title", "Demo <KG>"]) == 0
    page = out.read_text()
    assert page.startswith("<!doctype html>") and "Demo &lt;KG&gt;" in page
    assert "<script src" not in page and "<link" not in page and "cdn" not in page.lower()
    payload = page.split('id="data">', 1)[1].split("</script>", 1)[0]
    data = json.loads(payload)
    assert len(data["nodes"]) == 9 and data["colors"]["table"].startswith("#")
    join = next(edge for edge in data["edges"] if edge["s"] == "tickets" and edge["t"] == "teams")
    assert join["props"]["condition"] == "t.team_id = tm.team_id"
    assert "function edgeText(e)" in page
    assert all(
        0 <= n["x"] <= visualize.WIDTH and 0 <= n["y"] <= visualize.HEIGHT for n in data["nodes"]
    )


def test_visualize_escapes_script_breaking_titles(kg):
    path = kg / "core" / "segments" / "emea.md"
    path.write_text(path.read_text().replace("title: EMEA teams", "title: '</script><b>x'"))
    page = visualize.render_html(build_graph.build_graph(kg))
    assert "</script><b>" not in page.split('id="data">', 1)[1].split("</script>\n<script>", 1)[0]


def test_layout_is_deterministic(kg):
    g = build_graph.build_graph(kg)
    assert visualize.layout(g, seed=3) == visualize.layout(g, seed=3)
