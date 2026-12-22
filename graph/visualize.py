#!/usr/bin/env python3
"""Render the knowledge graph as one self-contained HTML file (no CDN, works offline).

    python graph/visualize.py                         # writes graph/output/kg_graph.html
    python graph/visualize.py --out /tmp/kg.html --seed 7

The layout is computed in Python (networkx spring layout), drawn as inline SVG, with a little
inline JavaScript for search, type filters, pan/zoom and a details panel on click.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from graph.build_graph import OUTPUT_DIR, _nx, build_graph, summarize  # noqa: E402

PALETTE = [
    "#4e79a7",
    "#f28e2b",
    "#e15759",
    "#76b7b2",
    "#59a14f",
    "#edc948",
    "#b07aa1",
    "#ff9da7",
    "#9c755f",
    "#bab0ac",
    "#1f77b4",
    "#2ca02c",
    "#d62728",
    "#9467bd",
]
WIDTH, HEIGHT, MARGIN = 1200, 800, 40


def layout(g, seed: int = 42) -> dict[str, tuple[float, float]]:
    nx = _nx()
    simple = nx.Graph(g)
    if len(simple) == 0:
        return {}
    pos = nx.spring_layout(simple, seed=seed, k=1.6 / max(1, len(simple)) ** 0.5, iterations=200)
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    span_x = (max(xs) - min(xs)) or 1.0
    span_y = (max(ys) - min(ys)) or 1.0
    return {
        n: (
            MARGIN + (x - min(xs)) / span_x * (WIDTH - 2 * MARGIN),
            MARGIN + (y - min(ys)) / span_y * (HEIGHT - 2 * MARGIN),
        )
        for n, (x, y) in pos.items()
    }


def type_colors(types: list[str]) -> dict[str, str]:
    return {t: PALETTE[i % len(PALETTE)] for i, t in enumerate(sorted(types))}


def render_html(g, seed: int = 42, title: str = "Knowledge graph") -> str:
    pos = layout(g, seed)
    colors = type_colors(sorted({t for _, t in g.nodes(data="type")}))
    degree = dict(_nx().Graph(g).degree)
    nodes = [
        {
            "id": n,
            "type": d.get("type", ""),
            "title": d.get("title", n),
            "path": d.get("path", ""),
            "x": round(pos[n][0], 1),
            "y": round(pos[n][1], 1),
            "r": round(5 + min(degree.get(n, 0), 20) * 0.6, 1),
        }
        for n, d in g.nodes(data=True)
    ]
    edges = [
        {"s": s, "t": t, "rel": d.get("rel", ""), "props": dict(sorted(d.items()))}
        for s, t, d in g.edges(data=True)
    ]
    data = {"nodes": nodes, "edges": edges, "colors": colors, "summary": summarize(g)}
    payload = json.dumps(data, default=str).replace("</", "<\\/")
    return (
        TEMPLATE.replace("__TITLE__", html.escape(title))
        .replace("__DATA__", payload)
        .replace("__VIEWBOX__", f"0 0 {WIDTH} {HEIGHT}")
    )


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
 body{margin:0;font:14px system-ui,sans-serif;color:#222;display:flex;height:100vh}
 #side{width:300px;padding:12px;overflow:auto;border-right:1px solid #ddd;background:#fafafa}
 #main{flex:1;position:relative} svg{width:100%;height:100%;cursor:grab;background:#fff}
 h1{font-size:16px;margin:0 0 8px} input[type=search]{width:100%;padding:6px;box-sizing:border-box}
 .legend label{display:block;margin:2px 0} .sw{display:inline-block;width:10px;height:10px;
 border-radius:50%;margin-right:6px} line{stroke:#bbb;stroke-width:1} line.hi{stroke:#333;stroke-width:2}
 circle{stroke:#fff;stroke-width:1.5;cursor:pointer} circle.dim,line.dim,text.dim{opacity:.12}
 text{font-size:10px;pointer-events:none;fill:#333} #info{margin-top:12px;white-space:pre-wrap}
 .muted{color:#777;font-size:12px}
</style></head><body>
<div id="side"><h1>__TITLE__</h1><div class="muted" id="sum"></div>
<p><input type="search" id="q" placeholder="Search id or title"></p>
<div class="legend" id="legend"></div><div id="info" class="muted">Click a node for details.</div></div>
<div id="main"><svg id="svg" viewBox="__VIEWBOX__" role="img" aria-label="Knowledge graph">
<g id="edges"></g><g id="nodes"></g><g id="labels"></g></svg></div>
<script type="application/json" id="data">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent),NS='http://www.w3.org/2000/svg';
const byId={},adj={},hidden=new Set();D.nodes.forEach(n=>{byId[n.id]=n;adj[n.id]=new Set()});
D.edges.forEach(e=>{adj[e.s].add(e.t);adj[e.t].add(e.s)});
const el=(t,a)=>{const x=document.createElementNS(NS,t);for(const k in a)x.setAttribute(k,a[k]);return x};
const E=document.getElementById('edges'),N=document.getElementById('nodes'),L=document.getElementById('labels');
D.edges.forEach(e=>{const a=byId[e.s],b=byId[e.t];e.el=el('line',{x1:a.x,y1:a.y,x2:b.x,y2:b.y});
 const details=Object.entries(e.props||{}).filter(([k,v])=>k!=='rel'&&v!=='');
 const t=el('title',{});t.textContent=e.s+' '+e.rel+' '+e.t+
  (details.length?'\\n'+details.map(([k,v])=>k+': '+v).join('\\n'):'');e.el.appendChild(t);E.appendChild(e.el)});
D.nodes.forEach(n=>{n.el=el('circle',{cx:n.x,cy:n.y,r:n.r,fill:D.colors[n.type]||'#999'});
 const t=el('title',{});t.textContent=n.id+' ('+n.type+')';n.el.appendChild(t);
 n.el.addEventListener('click',ev=>{ev.stopPropagation();focus(n.id)});N.appendChild(n.el);
 n.lb=el('text',{x:n.x+n.r+2,y:n.y+3});n.lb.textContent=n.id;L.appendChild(n.lb)});
const s=D.summary;document.getElementById('sum').textContent=s.nodes+' nodes, '+s.edges+' edges, '+
 s.components+' components'+(s.dangling.length?', '+s.dangling.length+' dangling refs':'');
const lg=document.getElementById('legend');Object.keys(D.colors).forEach(t=>{const c=D.nodes.filter(n=>n.type===t).length;
 const l=document.createElement('label');l.innerHTML='<input type="checkbox" checked> <span class="sw" style="background:'+
 D.colors[t]+'"></span>'+t+' ('+c+')';l.querySelector('input').onchange=ev=>{ev.target.checked?hidden.delete(t):hidden.add(t);draw()};lg.appendChild(l)});
let sel=null;
function draw(){const q=document.getElementById('q').value.trim().toLowerCase();
 const keep=n=>!hidden.has(n.type),match=n=>!q||n.id.toLowerCase().includes(q)||n.title.toLowerCase().includes(q);
 const near=sel?new Set([sel,...adj[sel]]):null;
 D.nodes.forEach(n=>{const vis=keep(n);n.el.style.display=n.lb.style.display=vis?'':'none';
  const dim=(q&&!match(n))||(near&&!near.has(n.id));n.el.classList.toggle('dim',dim);n.lb.classList.toggle('dim',dim)});
 D.edges.forEach(e=>{const vis=keep(byId[e.s])&&keep(byId[e.t]);e.el.style.display=vis?'':'none';
  const on=sel&&(e.s===sel||e.t===sel);e.el.classList.toggle('hi',!!on);e.el.classList.toggle('dim',!!sel&&!on)})}
function edgeText(e){const details=Object.entries(e.props||{}).filter(([k,v])=>k!=='rel'&&v!=='')
 .map(([k,v])=>k+': '+v);return '  '+e.rel+(details.length?' ('+details.join('; ')+')':'')}
function focus(id){sel=id;const n=byId[id],out=D.edges.filter(e=>e.s===id).map(e=>edgeText(e)+' -> '+e.t),
 inc=D.edges.filter(e=>e.t===id).map(e=>'  '+e.s+' -> '+edgeText(e).trim());
 document.getElementById('info').textContent=n.title+'\\n'+n.id+' | '+n.type+'\\n'+n.path+
 '\\n\\nOutgoing:\\n'+(out.join('\\n')||'  none')+'\\n\\nIncoming:\\n'+(inc.join('\\n')||'  none');draw()}
document.getElementById('q').oninput=draw;
const svg=document.getElementById('svg');let vb=svg.getAttribute('viewBox').split(' ').map(Number),drag=null;
svg.addEventListener('click',()=>{sel=null;document.getElementById('info').textContent='Click a node for details.';draw()});
svg.addEventListener('wheel',ev=>{ev.preventDefault();const f=ev.deltaY>0?1.1:0.9,r=svg.getBoundingClientRect(),
 mx=vb[0]+(ev.clientX-r.left)/r.width*vb[2],my=vb[1]+(ev.clientY-r.top)/r.height*vb[3];
 vb=[mx-(mx-vb[0])*f,my-(my-vb[1])*f,vb[2]*f,vb[3]*f];svg.setAttribute('viewBox',vb.join(' '))},{passive:false});
svg.addEventListener('mousedown',ev=>{drag=[ev.clientX,ev.clientY]});window.addEventListener('mouseup',()=>{drag=null});
window.addEventListener('mousemove',ev=>{if(!drag)return;const r=svg.getBoundingClientRect();
 vb[0]-=(ev.clientX-drag[0])/r.width*vb[2];vb[1]-=(ev.clientY-drag[1])/r.height*vb[3];drag=[ev.clientX,ev.clientY];
 svg.setAttribute('viewBox',vb.join(' '))});
draw();
</script></body></html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=OUTPUT_DIR / "kg_graph.html")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--title", default="Knowledge graph")
    args = ap.parse_args(argv)
    g = build_graph(args.kg_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_html(g, args.seed, args.title), encoding="utf-8")
    print(f"wrote {args.out} ({g.number_of_nodes()} nodes, {g.number_of_edges()} edges)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
