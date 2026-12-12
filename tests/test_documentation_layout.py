"""Responsive layout contracts for the standalone HTML guides."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_cheatsheet_stacks_sections_and_scrolls_wide_tables_on_mobile():
    page = (ROOT / "docs" / "cheatsheet.html").read_text()

    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    assert "table{display:block;max-width:100%;overflow-x:auto" in page
    assert "@media (max-width:600px){.grid{grid-template-columns:minmax(0,1fr)" in page


def test_onboarding_keeps_navigation_and_content_usable_on_small_screens():
    page = (ROOT / "docs" / "onboarding.html").read_text()

    assert "@media (max-width:860px){.layout{display:block}" in page
    assert ":not(pre)>code{overflow-wrap:anywhere}" in page
    assert "table{display:block;max-width:100%;overflow-x:auto" in page
    assert "pre{background:var(--code)" in page and "overflow:auto}" in page
