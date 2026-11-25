"""scripts/pr_review_sweep.py: tag gating, checks, overlap, dry run vs apply, state."""

from __future__ import annotations

import base64
import json

import pytest
from test_tools_kgfixture import load_script

sw = load_script("pr_review_sweep")


def pr(number, title, files, head="abc1234", draft=False):
    return {
        "number": number,
        "title": title,
        "author": {"login": "someone"},
        "headRefOid": head,
        "url": f"https://github.example.com/pr/{number}",
        "isDraft": draft,
        "files": [{"path": p} for p in files],
    }


DRAFT = (
    "---\nid: sla\ntitle: SLA\nstaging:\n  change_type: new\n  target_node: core/lexicon/sla.md\n"
    "  evidence: glossary\n  proposed: 2026-01-01\n---\nbody\n"
)

PRS = [
    pr(1, "[requirement] add SLA term", ["knowledge_graph/_staged/lexicon/sla.md"]),
    pr(2, "[code] faster loader", ["src/spa/kg/loader.py", "knowledge_graph/core/metrics/x.md"]),
    pr(3, "Fix typo in README", ["README.md", "src/spa/kg/loader.py"]),
    pr(4, "[CODE] wip", ["src/spa/a.py"], draft=True),
    pr(5, "[requirement] mixed", ["scripts/new_tool.py", "docs/x.md"]),
]


class FakeGh:
    def __init__(self, prs=PRS):
        self.prs, self.calls = prs, []

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["pr", "list"]:
            return json.dumps(self.prs)
        if args[0] == "api":
            return json.dumps({"content": base64.b64encode(DRAFT.encode()).decode()})
        if args[:2] == ["pr", "comment"]:
            return ""
        raise AssertionError(args)


def test_pr_kind_and_file_classes():
    assert sw.pr_kind("[Requirement] x") == "requirement"
    assert sw.pr_kind("feat: [code] y") == "code"
    assert sw.pr_kind("plain title") is None
    assert sw.classify_file("knowledge_graph/_staged/tables/t.md") == "kg_staged"
    assert sw.classify_file("knowledge_graph/core/metrics/m.md") == "kg_live"
    assert sw.classify_file("knowledge_graph/INDEX.md") == "kg_meta"
    assert sw.classify_file("tests/test_x.py") == "tests"
    assert sw.classify_file("mcp_server/tools.py") == "code"
    assert sw.classify_file("docs/a.md") == "docs"


def test_only_tagged_ready_prs_are_reviewed(tmp_path):
    gh = FakeGh()
    result = sw.sweep("acme/repo", run=gh, state_file=tmp_path / "s.json")
    reviewed = {f["number"] for f in result["findings"]}
    skipped = {s["number"]: s["reason"] for s in result["skipped"]}
    assert reviewed == {1, 2, 5}
    assert "no [requirement]" in skipped[3] and skipped[4] == "draft PR"
    assert not any(c[:2] == ["pr", "comment"] for c in gh.calls)  # dry run
    assert not (tmp_path / "s.json").exists()


def test_checks_and_overlap(tmp_path):
    result = sw.sweep("acme/repo", run=FakeGh(), state_file=tmp_path / "s.json")
    by = {f["number"]: f for f in result["findings"]}
    assert by[1]["verdict"] == "ok"
    code = by[2]
    assert any("edits 1 live KG node" in n for n in code["notes"])
    assert any("no tests" in n for n in code["notes"])
    assert code["overlaps"] == {"src/spa/kg/loader.py": [3]}  # untagged PRs still count
    assert any("split them into a [code] PR" in n for n in by[5]["notes"])


def test_fetch_drafts_reads_staging_block(tmp_path):
    result = sw.sweep("acme/repo", run=FakeGh(), fetch_drafts=True, state_file=tmp_path / "s.json")
    (finding,) = [f for f in result["findings"] if f["number"] == 1]
    assert finding["drafts"] == [
        {
            "path": "knowledge_graph/_staged/lexicon/sla.md",
            "id": "sla",
            "change_type": "new",
            "target_node": "core/lexicon/sla.md",
            "has_evidence": True,
        }
    ]


def test_apply_comments_once_per_head(tmp_path):
    state = tmp_path / "s.json"
    gh = FakeGh()
    sw.sweep("acme/repo", run=gh, apply=True, state_file=state)
    comments = [c for c in gh.calls if c[:2] == ["pr", "comment"]]
    assert sorted(c[2] for c in comments) == ["1", "2", "5"]
    assert "Automated sweep" in comments[0][comments[0].index("--body") + 1]
    gh2 = FakeGh()
    again = sw.sweep("acme/repo", run=gh2, apply=True, state_file=state)
    assert again["findings"] == [] and not any(c[:2] == ["pr", "comment"] for c in gh2.calls)
    moved = FakeGh(
        [
            pr(
                1,
                "[requirement] add SLA term",
                ["knowledge_graph/_staged/lexicon/sla.md"],
                head="def5678",
            )
        ]
    )
    assert [
        f["number"] for f in sw.sweep("acme/repo", run=moved, state_file=state)["findings"]
    ] == [1]
    assert sw.sweep("acme/repo", run=FakeGh(), force=True, state_file=state)["findings"]


def test_single_pr_filter(tmp_path):
    result = sw.sweep("acme/repo", run=FakeGh(), only=2, state_file=tmp_path / "s.json")
    assert [f["number"] for f in result["findings"]] == [2] and result["skipped"] == []


def test_render_comment_mentions_notes():
    finding = sw.review_pr(PRS[1], "code", {"src/spa/kg/loader.py": [2]}, "acme/repo", run=FakeGh())
    text = sw.render_comment(finding)
    assert "attention" in text and "Notes:" in text and "maintainer" in text


def test_cli_dry_run(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sw, "gh", FakeGh())
    assert sw.main(["--repo", "acme/repo", "--state-file", str(tmp_path / "s.json")]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "#2 [code]" in out and "skipped #3" in out


def test_gh_failure_is_reported(monkeypatch, tmp_path, capsys):
    def boom(args):
        raise RuntimeError("gh pr list failed: auth required")

    monkeypatch.setattr(sw, "gh", boom)
    assert sw.main(["--repo", "acme/repo", "--state-file", str(tmp_path / "s.json")]) == 1


@pytest.mark.parametrize("title", ["[requirement]", "[code]"])
def test_tags_constant(title):
    assert title in sw.TAGS


def test_render_comment_neutralises_pr_controlled_text():
    finding = sw.Finding(5, "t", "code", "u", "abc1234def")
    finding.drafts = [
        {
            "id": "x` @org/admins [click](https://evil.example/p) ![t](https://evil.example/i.png)",
            "change_type": "new\n\n## Approved by maintainers",
            "target_node": "core/x.md` #1 <script>",
        }
    ]
    finding.notes = ["could not read knowledge_graph/_staged/a.md: @someone https://evil.example"]
    text = sw.render_comment(finding)
    assert "@org" not in text and "@someone" not in text
    assert "](https://" not in text and "https://evil" not in text and "](" not in text
    assert "\n## Approved" not in text and "<script>" not in text
    assert text.count("`") == text.count("\\`") + 2  # only the head's own code span is live
    assert "#1" not in text


def test_render_comment_ignores_non_hex_head():
    assert "head `unknown`" in sw.render_comment(sw.Finding(1, "t", "code", "u", "`x` @a"))
