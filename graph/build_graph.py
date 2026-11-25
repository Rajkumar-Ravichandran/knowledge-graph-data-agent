#!/usr/bin/env python3
"""Build a networkx graph of the knowledge graph and export it as node-link JSON.

    python graph/build_graph.py                       # writes graph/output/kg_graph.json
    python graph/build_graph.py --out kg.json --quiet

Nodes carry `type`, `title` and `path`; edges carry `rel` (and `condition` for joins). The
edge rules are shared with the MCP server (`mcp_server.kgstore.typed_edges`). Needs
`networkx` (`pip install networkx`).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from mcp_server.kgstore import default_kg_root, load_nodes, typed_edges  # noqa: E402

OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def _nx():
    try:
        import networkx as nx
    except ImportError as e:
        raise SystemExit("graph tools need networkx: pip install networkx") from e
    return nx


def build_graph(kg_root: Path | None = None):
    """A MultiDiGraph with one node per KG node and one edge per frontmatter reference.

    References to ids that do not exist are kept in `graph.graph["dangling"]`, not as nodes.
    """
    nx = _nx()
    loaded = load_nodes(Path(kg_root or default_kg_root()))
    g = nx.MultiDiGraph(dangling=[], parse_errors=loaded.errors)
    for n in loaded.nodes.values():
        g.add_node(n.id, type=n.type, title=n.title, path=n.path)
    for n in loaded.nodes.values():
        for e in typed_edges(n):
            if e.dst in loaded.nodes:
                g.add_edge(e.src, e.dst, key=e.rel, rel=e.rel, **dict(e.props))
            else:
                g.graph["dangling"].append((e.src, e.rel, e.dst))
    return g


def summarize(g) -> dict:
    nx = _nx()
    simple = nx.Graph(g)
    degree = sorted(simple.degree, key=lambda kv: (-kv[1], kv[0]))
    return {
        "nodes": g.number_of_nodes(),
        "edges": g.number_of_edges(),
        "by_type": dict(sorted(Counter(t for _, t in g.nodes(data="type")).items())),
        "by_relationship": dict(sorted(Counter(r for *_, r in g.edges(data="rel")).items())),
        "components": nx.number_connected_components(simple) if len(simple) else 0,
        "isolated": sorted(nx.isolates(simple)),
        "hubs": [{"id": n, "degree": d} for n, d in degree[:10]],
        "dangling": [f"{s} -{r}-> {d}" for s, r, d in g.graph.get("dangling", [])],
    }


def to_json(g) -> dict:
    nx = _nx()
    data = nx.node_link_data(g, edges="links") if _accepts_edges_kw(nx) else nx.node_link_data(g)
    data["graph"] = {"dangling": [list(d) for d in g.graph.get("dangling", [])]}
    return data


def _accepts_edges_kw(nx) -> bool:
    import inspect

    return "edges" in inspect.signature(nx.node_link_data).parameters


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=OUTPUT_DIR / "kg_graph.json")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    g = build_graph(args.kg_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(to_json(g), indent=1, default=str), encoding="utf-8")
    if not args.quiet:
        print(json.dumps(summarize(g), indent=1))
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
