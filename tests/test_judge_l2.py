import json

import pytest

from spa import cli
from spa.judge import Verdict
from spa.judge_l2 import DIMENSIONS, parse_l2_review


def scorecard(scores=None, verdict="pass", fixes="[]", notes=None):
    scores = scores or {dimension: 4 for dimension in DIMENSIONS}
    notes = notes or {dimension: "Checked against the report evidence." for dimension in DIMENSIONS}
    rows = ["| Dimension | Score | Note |", "|---|---:|---|"]
    rows.extend(
        f"| {dimension} | {scores[dimension]} | {notes[dimension]} |" for dimension in DIMENSIONS
    )
    return "\n".join([*rows, "", f"verdict: {verdict}", f"fixes: {fixes}", ""])


def test_l2_scorecard_accepts_complete_passing_review():
    review = parse_l2_review(scorecard())

    assert review.passed
    assert [score.dimension for score in review.scores] == list(DIMENSIONS)
    assert "L2 verdict: PASS" in review.render()


def test_l2_scorecard_accepts_failing_review_with_actionable_fix():
    scores = {dimension: 4 for dimension in DIMENSIONS}
    scores["Grounding"] = 2

    review = parse_l2_review(
        scorecard(scores, verdict="fail", fixes="\n- Trace the rate to the saved query.")
    )

    assert not review.passed
    assert review.fixes == ("Trace the rate to the saved query.",)
    assert review.to_dict()["verdict"] == "FAIL"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            scorecard().replace("| Clarity | 4 | Checked against the report evidence. |\n", ""),
            "missing dimensions",
        ),
        (scorecard().replace("verdict: pass", "verdict: pass\nverdict: pass"), "exactly one"),
        (scorecard().replace("| Rigor | 4 |", "| Rigor | 4.5 |"), "integer from 1 to 5"),
        (scorecard().replace("| Rigor | 4 |", "| Rigor | 0 |"), "integer from 1 to 5"),
        (scorecard().replace("| Rigor | 4 |", "| Rigor | 6 |"), "integer from 1 to 5"),
        (
            scorecard().replace(
                "| Clarity | 4 | Checked against the report evidence. |\n",
                "| Clarity | 4 | Checked against the report evidence. |\n"
                "| Clarity | 4 | Duplicate dimension. |\n",
            ),
            "more than once",
        ),
        (
            scorecard().replace(
                "| Clarity | 4 | Checked against the report evidence. |", "| Clarity | 4 |  |"
            ),
            "review note",
        ),
        (scorecard().replace("| Grounding | 4 |", "| Grounding | 2 |"), "passing scorecard"),
        (scorecard(fixes='["Follow up on an unresolved issue."]'), "passing scorecard"),
        (scorecard(verdict="fail", fixes="- Fix it."), "score of 2 or lower"),
        (
            scorecard(verdict="fail", scores={**{d: 4 for d in DIMENSIONS}, "Rigor": 2}),
            "at least one fix",
        ),
        (scorecard().replace("| Clarity | 4 |", "| Unknown | 4 |"), "unknown dimension"),
    ],
)
def test_l2_scorecard_rejects_incomplete_or_inconsistent_reviews(text, message):
    with pytest.raises(ValueError, match=message):
        parse_l2_review(text)


def test_judge_cli_emits_combined_machine_readable_verdict(tmp_path, monkeypatch, capsys):
    from spa import judge

    l1 = Verdict()
    l1.add("required sections", True)
    monkeypatch.setattr(judge, "judge_report", lambda *_args: l1)
    monkeypatch.setattr("spa.kg.load_graph", lambda: object())
    report = tmp_path / "report.md"
    review = tmp_path / "judge_l2.md"
    report.write_text("report", encoding="utf-8")
    review.write_text(scorecard(), encoding="utf-8")

    result = cli.main(["judge", str(report), "--l2-review", str(review), "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert result == 0
    assert payload["verdict"] == "PASS"
    assert payload["l1"]["verdict"] == "PASS"
    assert payload["l2"]["verdict"] == "PASS"
    assert len(payload["l2"]["scores"]) == len(DIMENSIONS)


def test_judge_cli_skips_l2_when_l1_fails(tmp_path, monkeypatch, capsys):
    from spa import judge

    l1 = Verdict()
    l1.add("required sections", False, "missing")
    monkeypatch.setattr(judge, "judge_report", lambda *_args: l1)
    monkeypatch.setattr("spa.kg.load_graph", lambda: object())
    report = tmp_path / "report.md"
    review = tmp_path / "judge_l2.md"
    report.write_text("report", encoding="utf-8")
    review.write_text(scorecard(), encoding="utf-8")

    result = cli.main(["judge", str(report), "--l2-review", str(review), "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert result == 1
    assert payload["verdict"] == "FAIL"
    assert payload["l2"]["verdict"] == "SKIPPED"


def test_judge_cli_fails_when_l2_scorecard_fails(tmp_path, monkeypatch, capsys):
    from spa import judge

    l1 = Verdict()
    l1.add("required sections", True)
    monkeypatch.setattr(judge, "judge_report", lambda *_args: l1)
    monkeypatch.setattr("spa.kg.load_graph", lambda: object())
    scores = {dimension: 4 for dimension in DIMENSIONS}
    scores["Grounding"] = 2
    report = tmp_path / "report.md"
    review = tmp_path / "judge_l2.md"
    report.write_text("report", encoding="utf-8")
    review.write_text(
        scorecard(scores, verdict="fail", fixes="\n- Trace claims to the saved query."),
        encoding="utf-8",
    )

    result = cli.main(["judge", str(report), "--l2-review", str(review), "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert result == 1
    assert payload["l1"]["verdict"] == "PASS"
    assert payload["l2"]["verdict"] == "FAIL"
    assert payload["verdict"] == "FAIL"
