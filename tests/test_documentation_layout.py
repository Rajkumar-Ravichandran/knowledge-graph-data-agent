"""Responsive layout contracts for the standalone HTML guides."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_cheatsheet_stacks_sections_and_names_keyboard_scroll_regions():
    page = (ROOT / "docs" / "cheatsheet.html").read_text()

    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    assert (
        '<div class="table-scroll" role="region" aria-label="Knowledge graph enum values" tabindex="0"><table>'
        in page
    )
    assert (
        '<div class="table-scroll" role="region" aria-label="Environment variable descriptions" tabindex="0"><table>'
        in page
    )
    assert ".table-scroll:focus-visible{outline:2px solid var(--accent);outline-offset:2px}" in page
    assert "@media (max-width:600px){.grid{grid-template-columns:minmax(0,1fr)" in page


def test_onboarding_keeps_navigation_and_names_keyboard_scroll_regions():
    page = (ROOT / "docs" / "onboarding.html").read_text()

    assert "@media (max-width:860px){.layout{display:block}" in page
    assert ":not(pre)>code{overflow-wrap:anywhere}" in page
    assert (
        '<div class="table-scroll" role="region" aria-label="Optional dependency extras" tabindex="0"><table>'
        in page
    )
    assert ".table-scroll:focus-visible{outline:2px solid var(--accent);outline-offset:2px}" in page
    assert "pre{background:var(--code)" in page and "overflow:auto}" in page
