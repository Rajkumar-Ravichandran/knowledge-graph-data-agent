"""Responsive layout contracts for the standalone HTML guides."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_setup_examples_do_not_pin_one_python_minor_version():
    pages = (
        "README.md",
        "AGENT_QUICKSTART.md",
        "docs/ONBOARDING.md",
        "docs/index.html",
        "docs/onboarding.html",
        "docs/cheatsheet.html",
    )

    for path in pages:
        page = (ROOT / path).read_text()
        assert re.search(r"make setup PYTHON=python3(?![.\d])", page)
        assert not re.search(r"make setup PYTHON=python3\.\d+", page)


def test_homepage_command_heading_matches_setup_steps():
    page = (ROOT / "docs" / "index.html").read_text()

    assert "<h2>Start in four commands</h2>" in page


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


def test_onboarding_toc_is_expanded_on_desktop_and_collapsed_on_small_screens():
    page = (ROOT / "docs" / "onboarding.html").read_text()

    assert "<details open><summary>On this page</summary>" in page
    assert "const desktopLayout = window.matchMedia('(min-width: 861px)')" in page
    assert "syncGuideNavigation(desktopLayout)" in page
    assert "nav details>summary{display:block" in page
