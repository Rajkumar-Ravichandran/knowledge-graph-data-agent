#!/usr/bin/env python3
"""Build docs/dashboard/index.html: knowledge graph coverage and crawler status on one page.

    python scripts/build_dashboard.py                    # uses the local crawl manifest if any
    python scripts/build_dashboard.py --no-crawls --date 2026-01-01 --out /tmp/dash.html

The page is a single self-contained HTML file (inline CSS, no scripts, no external assets),
suitable for GitHub Pages. Sections: headline numbers, nodes by type with heading/caveat
coverage, quality gaps (stale, dangling references, tables without mandatory filters),
staged drafts awaiting review, and crawl history with artifact status.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
from collections import Counter
from pathlib import Path

from spa.crawler.manifest import Manifest, default_manifest_path
from spa.kg.freshness import NODE_STALE_DAYS, stale_nodes
from spa.kg.loader import Graph, load_graph
from spa.kg.review import list_drafts
from spa.kg.taxonomy import TYPE_HEADINGS
from spa.paths import KG_ROOT, REPO_ROOT

OUT = REPO_ROOT / "docs" / "dashboard" / "index.html"
REF_FIELDS = (
    "related",
    "queries_tables",
    "computes_metrics",
    "analyzes",
    "affects_metrics",
    "metrics",
    "segments",
)


def kg_stats(graph: Graph, today: dt.date) -> dict:
    by_type = Counter(n.type for n in graph.nodes.values())
    by_facet = Counter(n.path.relative_to(graph.root).parts[0] for n in graph.nodes.values())
    headings_ok: Counter[str] = Counter()
    for n in graph.nodes.values():
        if all(h in n.body for h in TYPE_HEADINGS.get(n.type, ())):
            headings_ok[n.type] += 1
    dangling = sorted(
        {
            f"{n.id} -> {ref}"
            for n in graph.nodes.values()
            for key in REF_FIELDS
            for ref in (n.get(key) if isinstance(n.get(key), list) else [])
            if str(ref) not in graph.nodes
        }
    )
    drafts = list_drafts(graph.root)
    staged = Counter(d.path.parent.name for d in drafts)
    staged_root = graph.root / "_staged"
    rejected = (
        len(list((staged_root / "_rejected").rglob("*.md")))
        if (staged_root / "_rejected").exists()
        else 0
    )
    return {
        "total": len(graph.nodes),
        "by_type": dict(sorted(by_type.items())),
        "by_facet": dict(sorted(by_facet.items())),
        "headings_ok": dict(headings_ok),
        "stale": stale_nodes(graph, today, NODE_STALE_DAYS),
        "dangling": dangling,
        "no_filters": sorted(
            n.id for n in graph.of_type("table") if not n.get("mandatory_filters")
        ),
        "no_caveats": sorted(n.id for n in graph.of_type("metric") if "## Caveats" not in n.body),
        "staged": dict(sorted(staged.items())),
        "drafts": [
            {
                "id": d.id,
                "title": str(d.meta.get("title", d.id)),
                "change_type": d.change_type,
                "target": d.target,
                "proposed": str(d.staging.get("proposed", "")),
            }
            for d in drafts
        ],
        "rejected": rejected,
        "parse_errors": len(graph.errors),
    }


def _e(x: object) -> str:
    return html.escape(str(x))


def _bar(value: int, total: int) -> str:
    pct = 0 if not total else round(100 * value / total)
    return f'<div class="bar"><span style="width:{pct}%"></span></div><small>{pct}%</small>'


def _card(label: str, value: object, warn: bool = False) -> str:
    return f'<div class="card{" warn" if warn else ""}"><b>{_e(value)}</b><span>{_e(label)}</span></div>'


def _list(items: list[str], empty: str = "None.", limit: int = 30) -> str:
    if not items:
        return f"<p class='muted'>{_e(empty)}</p>"
    more = f"<li class='muted'>and {len(items) - limit} more</li>" if len(items) > limit else ""
    return (
        "<ul>" + "".join(f"<li><code>{_e(i)}</code></li>" for i in items[:limit]) + more + "</ul>"
    )


def render(kg: dict, crawls: list[dict], today: dt.date) -> str:
    type_rows = []
    for t, n in kg["by_type"].items():
        heads = TYPE_HEADINGS.get(t)
        cov = _bar(kg["headings_ok"].get(t, 0), n) if heads else "<small class='muted'>n/a</small>"
        type_rows.append(f"<tr><td>{_e(t)}</td><td class='num'>{n}</td><td>{cov}</td></tr>")
    staged_total = sum(kg["staged"].values())
    crawl_rows = "".join(
        f"<tr><td><code>{_e(c['crawl_id'])}</code></td><td>{_e(c['source'])}@{_e(c['ref'])}</td>"
        f"<td class='num'>{c['files']}</td><td class='num'>{c['fetched']}</td>"
        f"<td class='num'>{c['unchanged']}</td><td class='num'>{c['artifacts']}</td>"
        f"<td class='num'>{c['staged']}</td><td class='num'>{c['promoted']}</td>"
        f"<td class='num'>{c['rejected']}</td><td class='num'>{c['errors']}</td></tr>"
        for c in reversed(crawls)
    )
    crawl_html = (
        "<div class='table-scroll' role='region' aria-label='Crawl history' tabindex='0'>"
        "<table class='crawl-history'><caption>Recent crawler runs</caption><thead><tr><th scope='col'>crawl</th>"
        "<th scope='col'>source</th><th scope='col'>files</th><th scope='col'>fetched</th>"
        "<th scope='col'>unchanged</th><th scope='col'>artifacts</th><th scope='col'>staged</th>"
        "<th scope='col'>promoted</th><th scope='col'>rejected</th><th scope='col'>errors</th>"
        f"</tr></thead><tbody>{crawl_rows}</tbody></table></div>"
        if crawls
        else "<p class='muted'>No crawls recorded yet. Run <code>python scripts/crawl_github.py crawl "
        "&lt;owner&gt;/&lt;repo&gt;</code>, then rebuild this page.</p>"
    )
    facets = ", ".join(f"{_e(k)}: {v}" for k, v in kg["by_facet"].items())
    staged_list = [f"{k}: {v}" for k, v in kg["staged"].items()]
    staged_summary = _list(staged_list) if staged_list else ""
    review_note = (
        "Drafts remain staged until a person reviews and approves them."
        if staged_total
        else "Use <code>spa kg review list</code> to inspect the review queue."
    )
    draft_rows = "".join(
        "<tr>"
        f"<td><code>{_e(d['id'])}</code><br>{_e(d['title'])}</td>"
        f"<td>{_e(d['change_type'])}</td><td><code>{_e(d['target'])}</code></td>"
        f"<td>{_e(d['proposed'])}</td></tr>"
        for d in kg["drafts"]
    )
    draft_table = (
        "<div class='table-scroll' role='region' aria-label='Staged draft review queue' tabindex='0'>"
        "<table><caption>Staged changes awaiting human review</caption><thead><tr><th scope='col'>draft</th><th scope='col'>change</th>"
        "<th scope='col'>proposed target</th><th scope='col'>proposed date</th></tr></thead>"
        f"<tbody>{draft_rows}</tbody></table></div>"
        if draft_rows
        else "<p class='muted'>Nothing awaiting review.</p>"
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Knowledge graph dashboard</title>
<style>
body{{font:15px/1.5 system-ui,sans-serif;color:#1d2433;max-width:1080px;margin:0 auto;padding:24px}}
h1{{margin:0}} h2{{margin-top:32px;border-bottom:1px solid #e3e6ec;padding-bottom:4px}}
.muted{{color:#6b7385}} .cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:12px;margin:16px 0}}
.card{{min-width:0;border:1px solid #e3e6ec;border-radius:8px;padding:12px}}
.card b{{display:block;font-size:26px}} .card span{{color:#6b7385;font-size:13px}}
.card.warn{{border-color:#e8a33d;background:#fff8ec}}
table{{border-collapse:collapse;width:100%}} td,th{{padding:6px 8px;border-bottom:1px solid #eef0f4;text-align:left}}
.table-scroll{{max-width:100%;overflow-x:auto}}
.table-scroll:focus-visible{{outline:2px solid #4e79a7;outline-offset:2px}}
.crawl-history{{min-width:760px}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}
.bar{{display:inline-block;width:140px;height:8px;background:#eef0f4;border-radius:4px;margin-right:6px}}
.bar span{{display:block;height:8px;background:#4e79a7;border-radius:4px}}
.coverage-table{{table-layout:fixed}}
caption{{text-align:left;font-weight:600;padding:8px 0;color:#1d2433}}
.coverage-table th:first-child,.coverage-table td:first-child{{width:34%;overflow-wrap:anywhere}}
.coverage-table th:nth-child(2),.coverage-table td:nth-child(2){{width:14%}}
.coverage-table th:nth-child(3),.coverage-table td:nth-child(3){{width:52%;overflow-wrap:anywhere}}
.coverage-table .bar{{display:block;width:min(140px,100%);margin-right:0}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:16px}}
code{{font-size:13px}}
</style></head><body><main id="main-content">
<h1>Knowledge graph dashboard</h1>
<p class="muted">Generated {today.isoformat()} by <code>scripts/build_dashboard.py</code>. Facets: {facets}.</p>
<div class="cards">
{_card("nodes", kg["total"])}{_card("node types", len(kg["by_type"]))}
{_card("staged drafts", staged_total, staged_total > 0)}
{_card(f"not verified in {NODE_STALE_DAYS} days", len(kg["stale"]), bool(kg["stale"]))}
{_card("dangling references", len(kg["dangling"]), bool(kg["dangling"]))}
{_card("crawls", len(crawls))}
</div>
<h2>Coverage by type</h2>
<table class='coverage-table'><caption>Knowledge graph coverage by node type</caption><thead><tr><th scope='col'>type</th><th scope='col'>nodes</th><th scope='col'>canonical headings present</th></tr></thead><tbody>{"".join(type_rows)}</tbody></table>
<h2>Quality gaps</h2>
<div class="grid">
<div><h3>Stale nodes</h3>{_list([f"{s.id} ({s.reason})" for s in kg["stale"]])}</div>
<div><h3>Dangling references</h3>{_list(kg["dangling"])}</div>
<div><h3>Metrics without caveats</h3>{_list(kg["no_caveats"])}</div>
</div>
<h2>Filter policy inventory</h2>
<p class="muted">Some tables do not need a mandatory filter. Review this list only when a table should require one.</p>
<h3>Tables without a mandatory filter</h3>
{_list(kg["no_filters"], "Every table has a mandatory filter.")}
<h2>Review queue</h2>
<p>{staged_total} staged draft(s), {kg["rejected"]} rejected. {review_note}</p>
{draft_table}
{staged_summary}
<h2>Crawler</h2>
{crawl_html}
</main></body></html>
"""


def build(
    kg_root: Path | None, manifest_path: Path | None, today: dt.date, crawls_on: bool = True
) -> str:
    graph = load_graph(kg_root or KG_ROOT)
    crawls: list[dict] = []
    if crawls_on:
        manifest = Manifest.load(manifest_path or default_manifest_path())
        manifest.refresh_status(graph.root)
        crawls = manifest.summary()
    return render(kg_stats(graph, today), crawls, today)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--manifest", type=Path, default=None)
    ap.add_argument("--no-crawls", action="store_true", help="omit local crawl history")
    ap.add_argument("--date", type=dt.date.fromisoformat, default=None)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    page = build(args.kg_root, args.manifest, args.date or dt.date.today(), not args.no_crawls)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
