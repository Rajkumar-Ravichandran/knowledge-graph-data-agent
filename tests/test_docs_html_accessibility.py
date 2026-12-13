from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ChecklistParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.label_depth = 0
        self.unlabelled_checkboxes: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "label":
            self.label_depth += 1
        if tag == "input" and attributes.get("type") == "checkbox" and self.label_depth == 0:
            self.unlabelled_checkboxes.append(attributes.get("id", "(no id)"))

    def handle_endtag(self, tag: str) -> None:
        if tag == "label":
            self.label_depth -= 1


def _rgb(hex_color: str) -> tuple[float, float, float]:
    value = hex_color.removeprefix("#")
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    return tuple(
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    )


def _contrast_ratio(first: str, second: str) -> float:
    def luminance(color: str) -> float:
        weights = (0.2126, 0.7152, 0.0722)
        return sum(weight * channel for weight, channel in zip(weights, _rgb(color), strict=True))

    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_public_guide_code_blocks_are_keyboard_accessible() -> None:
    for page in ("index.html", "onboarding.html"):
        content = (ROOT / "docs" / page).read_text()
        code_blocks = re.findall(r"<pre\b([^>]*)>", content)

        assert code_blocks
        assert all(re.search(r'\btabindex="0"', attributes) for attributes in code_blocks)
        assert "pre:focus-visible" in content


def test_onboarding_checklist_boxes_have_text_labels() -> None:
    parser = ChecklistParser()
    parser.feed((ROOT / "docs" / "onboarding.html").read_text())

    assert len(parser.unlabelled_checkboxes) == 0


def test_onboarding_has_a_keyboard_skip_link_to_main_content() -> None:
    content = (ROOT / "docs" / "onboarding.html").read_text()

    assert re.search(
        r'<body>\s*<a class="skip-link" href="#main-content">Skip to main content</a>',
        content,
    )
    assert '<main id="main-content" tabindex="-1">' in content
    assert ".skip-link:focus" in content


def test_cheatsheet_warning_color_meets_text_contrast_in_both_themes() -> None:
    content = (ROOT / "docs" / "cheatsheet.html").read_text()
    light_theme = re.search(r":root\{([^}]+)\}", content)
    dark_theme = re.search(r"@media \(prefers-color-scheme:dark\)\{:root\{([^}]+)\}\}", content)

    assert light_theme and dark_theme
    for theme in (light_theme.group(1), dark_theme.group(1)):
        warning = re.search(r"--warn:(#[0-9a-fA-F]{6})", theme)
        background = re.search(r"--bg:(#[0-9a-fA-F]{6})", theme)
        assert warning and background
        assert _contrast_ratio(warning.group(1), background.group(1)) >= 4.5


def test_cheatsheet_tables_have_column_and_row_headers() -> None:
    content = (ROOT / "docs" / "cheatsheet.html").read_text()
    tables = re.findall(r"<table>(.*?)</table>", content, re.DOTALL)

    assert len(tables) == 4
    for table in tables:
        assert re.search(r'<thead>\s*<tr>\s*<th scope="col">', table)
        rows = re.findall(r"<tr>(.*?)</tr>", table, re.DOTALL)
        assert len(rows) > 1
        assert all(re.match(r'\s*<th scope="row">', row) for row in rows[1:])
