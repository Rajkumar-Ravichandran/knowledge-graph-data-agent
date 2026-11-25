"""audit_kg_frontmatter.py and fix_kg_frontmatter.py."""

from __future__ import annotations

import pytest
from test_tools_kgfixture import load_script, make_kg

audit_mod = load_script("audit_kg_frontmatter")
fix_mod = load_script("fix_kg_frontmatter")

BROKEN = {
    "core/lexicon/sla.md": '---\ntitle: SLA\nlinks: ["[[core/tables/tickets.md|Tickets]]", teams]\n'
    "term: SLA\nmeans: x\nlast_updated: 2026-01-01\n---\n\n# SLA\n",
    "core/lexicon/wip.md": "---\nid: wip\ntitle: WIP\ntype: lexicon\nlast_verified: 2026-01-01\n"
    "related:\n  - core/tables/tickets.md\n  - '[[teams]]'\n  - ghost\nterm: WIP\nmeans: y\n---\nbody\n",
    "core/lexicon/notype.md": "---\nid: notype\nlast_verified: 2026-01-01\nterm: N\nmeans: z\n---\n\n# No type here\n",
    "core/lexicon/badyaml.md": "---\nid: [unclosed\n---\nbody\n",
    "core/lexicon/wrongtype.md": "---\nid: wrongtype\ntitle: W\ntype: metric\nlast_verified: 2026-01-01\n"
    "related: []\n---\n",
    "log/findings/2026-01-01-dated.md": "---\ntitle: Dated\ntype: finding\nrelated: []\n---\n",
}


@pytest.fixture()
def kg(tmp_path):
    root = make_kg(tmp_path / "kg")
    for rel, text in BROKEN.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def codes(defects, path):
    return {d.code for d in defects if d.path == path}


def test_clean_fixture_has_no_defects(tmp_path):
    assert audit_mod.audit(make_kg(tmp_path / "clean")) == []


def test_audit_finds_each_defect(kg):
    d = audit_mod.audit(kg)
    assert codes(d, "core/lexicon/sla.md") == {
        "missing-id",
        "missing-type",
        "links-key",
        "last-updated",
    }
    assert codes(d, "core/lexicon/wip.md") == {"related-not-bare", "related-unknown"}
    assert codes(d, "core/lexicon/notype.md") == {
        "missing-title",
        "missing-type",
        "missing-related",
    }
    assert codes(d, "core/lexicon/badyaml.md") == {"frontmatter"}
    assert codes(d, "core/lexicon/wrongtype.md") == {"type-mismatch"}
    assert "missing-id" in codes(d, "log/findings/2026-01-01-dated.md")


def test_audit_cli_exit_codes(kg, tmp_path, capsys):
    assert audit_mod.main(["--kg-root", str(kg)]) == 1
    assert "auto-fixable" in capsys.readouterr().out
    assert audit_mod.main(["--kg-root", str(make_kg(tmp_path / "ok"))]) == 0


def test_normalize_ref():
    assert fix_mod.normalize_ref("[[core/metrics/fcr_rate.md|FCR]]") == "fcr_rate"
    assert fix_mod.normalize_ref("'teams'") == "teams"
    assert fix_mod.normalize_ref("sql-patterns/foo") == "foo"


def test_fix_dry_run_changes_nothing(kg):
    before = {p: p.read_text() for p in kg.rglob("*.md")}
    results = fix_mod.fix_all(kg, apply=False)
    assert "core/lexicon/sla.md" in results
    assert {p: p.read_text() for p in kg.rglob("*.md")} == before


def test_fix_apply_resolves_fixable_defects_and_is_idempotent(kg):
    fix_mod.fix_all(kg, apply=True)
    remaining = audit_mod.audit(kg)
    assert not [d for d in remaining if d.fixable], remaining
    sla = (kg / "core/lexicon/sla.md").read_text()
    assert "id: sla\n" in sla and "type: lexicon\n" in sla
    assert "related: [tickets, teams]" in sla and "last_verified: 2026-01-01" in sla
    assert "title: No type here" in (kg / "core/lexicon/notype.md").read_text()
    assert "id: dated\n" in (kg / "log/findings/2026-01-01-dated.md").read_text()
    wip = (kg / "core/lexicon/wip.md").read_text()
    assert "related: [tickets, teams, ghost]" in wip and "term: WIP" in wip
    snapshot = {p: p.read_text() for p in kg.rglob("*.md")}
    assert fix_mod.fix_all(kg, apply=True) == {}
    assert {p: p.read_text() for p in kg.rglob("*.md")} == snapshot
    assert {d.code for d in remaining} <= {"related-unknown", "frontmatter", "type-mismatch"}


def test_fix_leaves_body_untouched(kg):
    path = kg / "core/lexicon/sla.md"
    body = path.read_text().split("---", 2)[2]
    fix_mod.fix_all(kg, apply=True)
    assert path.read_text().split("---", 2)[2] == body


def test_fix_cli(kg, capsys):
    assert fix_mod.main(["--kg-root", str(kg)]) == 0
    assert "re-run with --apply" in capsys.readouterr().out
