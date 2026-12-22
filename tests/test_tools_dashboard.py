"""scripts/build_dashboard.py: KG coverage and crawl status page."""

from __future__ import annotations

import datetime as dt

from test_tools_kgfixture import REPO_ROOT, load_script, make_kg

from spa.crawler import run_crawl

dash = load_script("build_dashboard")
DAY = dt.date(2026, 1, 10)


def test_dashboard_without_crawls(tmp_path):
    kg = make_kg(tmp_path / "kg")
    out = tmp_path / "index.html"
    assert (
        dash.main(["--kg-root", str(kg), "--no-crawls", "--date", "2026-01-10", "--out", str(out)])
        == 0
    )
    page = out.read_text()
    assert "Generated 2026-01-10" in page and "No crawls recorded yet" in page
    assert "<script" not in page and "http" not in page
    assert page.count('<main id="main-content">') == 1
    assert "</main></body></html>" in page
    assert "minmax(min(150px,100%),1fr)" in page
    assert "minmax(min(300px,100%),1fr)" in page
    assert "<td>table</td><td class='num'>2</td>" in page
    assert "<caption>Knowledge graph coverage by node type</caption>" in page
    assert "<thead><tr><th scope='col'>type</th>" in page
    assert "<th scope='col'>canonical headings present</th></tr></thead><tbody>" in page
    assert page.count("Nothing awaiting review.") == 1
    assert "Drafts remain staged" not in page


def test_dashboard_shows_gaps_and_crawls(tmp_path):
    kg = make_kg(tmp_path / "kg")
    path = kg / "core" / "segments" / "emea.md"
    path.write_text(path.read_text().replace("related: []", "related: [ghost]"))
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.sql").write_text("SELECT o.id FROM ops.orders o")
    manifest = tmp_path / "m.json"
    run_crawl(str(src), kg_root=kg, manifest_path=manifest, today=DAY)
    page = dash.build(kg, manifest, DAY)
    assert "emea -&gt; ghost" in page
    assert "Filter policy inventory" in page
    filter_inventory = page.split("Filter policy inventory", maxsplit=1)[1].split(
        "Review queue", maxsplit=1
    )[0]
    assert "teams" in filter_inventory
    quality_gaps = page.split("Quality gaps", maxsplit=1)[1].split(
        "Filter policy inventory", maxsplit=1
    )[0]
    assert "teams" not in quality_gaps
    assert "crawl-2026-01-10-001" in page
    assert "<caption>Recent crawler runs</caption>" in page
    assert "<th scope='col'>artifacts</th>" in page
    assert (
        "<div class='table-scroll' role='region' aria-label='Crawl history' tabindex='0'>" in page
    )
    assert (
        "<table class='crawl-history'><caption>Recent crawler runs</caption><thead><tr><th scope='col'>crawl</th>"
        in page
    )
    assert ".table-scroll{max-width:100%;overflow-x:auto}" in page
    assert ".crawl-history{min-width:760px}" in page
    assert "<th>drafts</th>" not in page
    assert "tables: 1" in page  # one staged draft awaiting review


def test_dashboard_lists_staged_drafts_without_approving_them(tmp_path):
    kg = make_kg(tmp_path / "kg")
    draft = kg / "_staged" / "lexicon" / "draft.md"
    draft.parent.mkdir(parents=True)
    draft.write_text(
        "---\nid: new_term\ntitle: New term\ntype: lexicon\n"
        "staging:\n  status: staged\n  change_type: new\n"
        "  target_node: core/lexicon/new_term.md\n  proposed: 2026-01-09\n---\n\nDraft.\n"
    )
    page = dash.build(kg, None, DAY, crawls_on=False)
    assert "new_term" in page and "New term" in page
    assert "<caption>Staged changes awaiting human review</caption>" in page
    assert "core/lexicon/new_term.md" in page and "2026-01-09" in page
    assert "remain staged until a person reviews and approves them" in page
    assert "Nothing awaiting review." not in page
    assert draft.exists()


def test_dashboard_escapes_staged_draft_metadata(tmp_path):
    kg = make_kg(tmp_path / "kg")
    draft = kg / "_staged" / "lexicon" / "draft.md"
    draft.parent.mkdir(parents=True)
    draft.write_text(
        "---\nid: safe_id\ntitle: '<img src=x onerror=alert(1)>'\ntype: lexicon\n"
        "staging:\n  status: staged\n  change_type: new\n"
        "  target_node: '<script>alert(1)</script>'\n  proposed: 2026-01-09\n---\nBody.\n"
    )
    page = dash.build(kg, None, DAY, crawls_on=False)
    assert "&lt;img src=x onerror=alert(1)&gt;" in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<img src=x onerror=alert(1)>" not in page
    assert "<script>alert(1)</script>" not in page


def test_dashboard_is_deterministic(tmp_path):
    kg = make_kg(tmp_path / "kg")
    assert dash.build(kg, None, DAY, crawls_on=False) == dash.build(kg, None, DAY, crawls_on=False)


def test_committed_dashboard_exists_and_is_self_contained():
    page = (REPO_ROOT / "docs" / "dashboard" / "index.html").read_text()
    assert page.startswith("<!doctype html>") and "<script" not in page
    assert page.count('<main id="main-content">') == 1
    assert "</main></body></html>" in page
    assert "minmax(min(150px,100%),1fr)" in page
    assert "minmax(min(300px,100%),1fr)" in page
