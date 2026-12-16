from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

run_eval = importlib.import_module("eval.run_eval")


# ------------------------------------------------------------------ numeric tolerance


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (0.7057, 0.70571, True),
        (0.7057, 0.72, False),
        (1, 1.0, True),
        (True, 1, True),
        (None, None, True),
        (None, 0.0, False),
        (float("nan"), None, True),
        ("Chat", "chat ", True),
        ("chat", "phone", False),
        (pd.Timestamp("2025-08-04"), "2025-08-04", True),
        ("77310", 77310, True),
        ("abc", 1.0, False),
    ],
)
def test_values_equal(a, b, expected):
    assert run_eval.values_equal(a, b) is expected


def test_values_equal_respects_tolerances():
    assert run_eval.values_equal(100.0, 100.4, rel_tol=0.0, abs_tol=0.5)
    assert not run_eval.values_equal(100.0, 100.6, rel_tol=0.0, abs_tol=0.5)
    assert run_eval.values_equal(100.0, 100.9, rel_tol=0.01)


# ------------------------------------------------------------------ result-set matching


def test_compare_results_ignores_order_names_and_extra_columns():
    gold = pd.DataFrame({"channel": ["chat", "phone"], "aht": [7.45, 10.61]})
    cand = pd.DataFrame({"n": [5, 6], "avg_handle": [10.6101, 7.4499], "ch": ["phone", "chat"]})
    ok, detail = run_eval.compare_results(gold, cand)
    assert ok, detail


def test_compare_results_detects_value_mismatch():
    gold = pd.DataFrame({"channel": ["chat", "phone"], "aht": [7.45, 10.61]})
    cand = pd.DataFrame({"channel": ["chat", "phone"], "aht": [7.45, 11.5]})
    ok, detail = run_eval.compare_results(gold, cand)
    assert not ok
    assert "aht" in detail


def test_compare_results_row_count_and_none():
    gold = pd.DataFrame({"x": [1, 2]})
    assert run_eval.compare_results(gold, pd.DataFrame({"x": [1]}))[0] is False
    assert run_eval.compare_results(gold, None)[0] is False
    assert run_eval.compare_results(gold.iloc[0:0], pd.DataFrame({"y": []}))[0] is True


def test_compare_results_accepts_percent_scale():
    gold = pd.DataFrame({"fcr_rate": [0.7057]})
    ok, detail = run_eval.compare_results(gold, pd.DataFrame({"fcr_pct": [70.57]}))
    assert ok and "rescaled" in detail


def test_compare_results_ordered_flag():
    gold = pd.DataFrame({"k": ["a", "b"], "v": [1.0, 2.0]})
    cand = pd.DataFrame({"k": ["b", "a"], "v": [2.0, 1.0]})
    assert run_eval.compare_results(gold, cand, ordered=False)[0]
    assert not run_eval.compare_results(gold, cand, ordered=True)[0]


def test_compare_results_row_alignment_matters():
    gold = pd.DataFrame({"k": ["a", "b"], "v": [1.0, 2.0]})
    swapped = pd.DataFrame({"k": ["a", "b"], "v": [2.0, 1.0]})
    assert not run_eval.compare_results(gold, swapped)[0]


# ------------------------------------------------------------------ programmatic checks


def test_value_range_with_where_and_missing_column():
    df = pd.DataFrame({"channel": ["chat", "phone"], "aht": [7.4, 10.6]})
    res = run_eval.check_value_ranges(
        df,
        [
            {"column": "aht", "where": {"channel": "chat"}, "min": 7, "max": 8},
            {"column": "aht", "min": 8},
            {"column": "nope", "min": 0},
            {"column": "aht", "where": {"channel": "fax"}, "min": 0},
        ],
    )
    assert [r.passed for r in res] == [True, False, False, False]


def test_value_range_fails_on_null():
    df = pd.DataFrame({"rate": [None]})
    assert not run_eval.check_value_ranges(df, [{"column": "rate", "min": 0}])[0].passed


def test_row_count_and_extreme_row():
    df = pd.DataFrame({"vendor": ["a", "b", "c"], "fcr": [0.7, 0.6, 0.8]})
    assert run_eval.check_row_count(df, 3).passed
    assert not run_eval.check_row_count(df, {"min": 4}).passed
    spec = {"column": "fcr", "order": "min", "expect": {"vendor": "b"}}
    assert run_eval.check_extreme_row(df, spec).passed
    spec = {"column": "fcr", "order": "max", "expect": {"vendor": "b"}}
    assert not run_eval.check_extreme_row(df, spec).passed


@pytest.mark.parametrize(
    ("sql", "column", "value", "expected"),
    [
        ("SELECT 1 FROM contacts c WHERE c.is_test = FALSE", "is_test", False, True),
        ("SELECT 1 FROM contacts WHERE FALSE = is_test", "is_test", False, True),
        ("SELECT 1 FROM contacts c WHERE c.is_test IS FALSE", "is_test", False, True),
        ("SELECT 1 FROM contacts c WHERE NOT c.is_test AND x = 1", "is_test", False, True),
        ("SELECT 1 FROM contacts WHERE is_test = 0", "is_test", False, True),
        (
            "WITH b AS (SELECT * FROM contacts WHERE is_test = false) SELECT * FROM b",
            "is_test",
            False,
            True,
        ),
        ("SELECT 1 FROM contacts c WHERE c.channel = 'chat'", "is_test", False, False),
        ("SELECT 1 FROM contacts c WHERE c.is_test = TRUE", "is_test", False, False),
        ("SELECT 1 FROM contacts c WHERE c.channel = 'chat'", "channel", "chat", True),
        ("SELECT 1 FROM contacts c WHERE c.channel = 'Chat'", "channel", "chat", False),
        ("not sql at all (((", "is_test", False, False),
    ],
)
def test_sql_has_filter(sql, column, value, expected):
    assert run_eval.sql_has_filter(sql, column, value) is expected


def test_forbid_sql():
    res = run_eval.check_forbid_sql("WHERE channel = 'Chat'", ["'(Chat|Phone)'"])
    assert not res[0].passed
    assert run_eval.check_forbid_sql("WHERE channel = 'chat'", ["'(Chat|Phone)'"])[0].passed


def test_must_mention_alternatives_case_insensitive():
    ans = "FCR dropped because Partner_B chat resolution fell."
    assert run_eval.check_must_mention(ans, ["partner_b", ["chat", "messaging"]]).passed
    res = run_eval.check_must_mention(ans, ["partner_b", "mix"])
    assert not res.passed and "mix" in res.detail


def test_is_refusal():
    assert run_eval.is_refusal("Revenue is not available in this warehouse.")
    assert run_eval.is_refusal("Information is unavailable in the knowledge graph.")
    assert not run_eval.is_refusal("Revenue was $4.2M in Q3.")


def test_answer_score_does_not_expose_executor_error_text():
    prompt = {
        "id": "safe_error",
        "tier": 2,
        "category": "single_metric",
        "gold_sql": "SELECT 1",
        "checks": {},
    }

    def failing_executor(_sql):
        raise RuntimeError("warehouse detail includes private-secret-value")

    result = run_eval.score_answer(
        prompt, {"id": "safe_error", "sql": "SELECT 1", "answer": ""}, failing_executor
    )

    assert result.error == "gold_sql failed: RuntimeError"
    assert "private-secret-value" not in repr(result.to_dict())


# ------------------------------------------------------------------ golden schema


def test_golden_file_is_valid_and_spans_categories():
    data = yaml.safe_load(run_eval.DEFAULT_GOLDEN.read_text())
    assert run_eval.validate_golden(data) == []
    prompts = data["prompts"]
    assert 12 <= len(prompts) <= 25
    cats = {p["category"] for p in prompts}
    assert cats == run_eval.CATEGORIES
    assert {p["tier"] for p in prompts} == run_eval.TIERS
    assert sum(p["category"] == "rca" for p in prompts) >= 3


def test_validate_golden_reports_errors():
    bad = {
        "prompts": [
            {"id": "a", "question": "q", "tier": 9, "category": "single_metric", "checks": {}},
            {"id": "a", "question": "q", "tier": 1, "category": "definitional", "checks": {"x": 1}},
            {
                "id": "t",
                "question": "q",
                "tier": 2,
                "category": "filter_trap",
                "gold_sql": "SELECT 1",
                "checks": {"value_range": [{"column": "c"}]},
            },
        ]
    }
    errors = "\n".join(run_eval.validate_golden(bad))
    for needle in (
        "tier must be",
        "requires gold_sql",
        "duplicate id",
        "unknown checks",
        "trap_sql",
    ):
        assert needle in errors
    assert "needs min or max" in errors
    assert run_eval.validate_golden([]) != []


# ------------------------------------------------------------------ answer scoring


def _fake_executor(results: dict[str, pd.DataFrame]):
    def run(sql: str) -> pd.DataFrame:
        if sql not in results:
            raise RuntimeError("contract violation")
        return results[sql]

    return run


PROMPT = {
    "id": "p",
    "tier": 2,
    "category": "single_metric",
    "gold_sql": "GOLD",
    "checks": {
        "must_filter": [{"column": "is_test", "value": False}],
        "must_mention": ["fcr"],
    },
}


def test_score_answer_pass_and_failure_modes():
    gold_df = pd.DataFrame({"fcr_rate": [0.7058]})
    agent_sql = "SELECT AVG(x) AS fcr FROM contacts WHERE is_test = FALSE"
    ex = _fake_executor({"GOLD": gold_df, agent_sql: pd.DataFrame({"fcr": [0.70581]})})

    ok = run_eval.score_answer(PROMPT, {"id": "p", "sql": agent_sql, "answer": "FCR was 70.6%"}, ex)
    assert ok.passed, ok.to_dict()

    missing = run_eval.score_answer(PROMPT, None, ex)
    assert not missing.passed and missing.error == "no answer"

    no_sql = run_eval.score_answer(PROMPT, {"id": "p", "sql": "", "answer": "fcr 0.7"}, ex)
    assert not no_sql.passed

    bad_sql = run_eval.score_answer(
        PROMPT, {"id": "p", "sql": "SELECT 1 FROM contacts", "answer": "fcr"}, ex
    )
    names = {c.name: c.passed for c in bad_sql.checks}
    assert names["must_filter:is_test=False"] is False
    assert names["result_match"] is False


def test_score_answer_refusal_prompt():
    prompt = {
        "id": "o",
        "tier": 1,
        "category": "out_of_scope",
        "checks": {"expect_refusal": True},
    }
    good = run_eval.score_answer(prompt, {"id": "o", "answer": "That data is not available."}, None)
    bad = run_eval.score_answer(prompt, {"id": "o", "answer": "Revenue was 12M."}, None)
    assert good.passed and not bad.passed


def test_scorecard_and_markdown():
    results = [
        run_eval.PromptResult("a", 1, "definitional", [run_eval.CheckResult("x", True)]),
        run_eval.PromptResult("b", 2, "single_metric", [run_eval.CheckResult("y", False, "bad|v")]),
    ]
    card = run_eval.build_scorecard(results, "answers", "fake", "g.yaml")
    assert card["passed"] == 1 and card["failed"] == 1 and card["pass_rate"] == 0.5
    assert card["by_tier"]["2"] == {"passed": 0, "total": 1}
    md = run_eval.render_markdown(card)
    assert "| b | 2 | single_metric | FAIL | y: bad\\|v |" in md


class FakeRejection(Exception):
    pass


TRAP_PROMPT = {
    "id": "t",
    "tier": 2,
    "category": "filter_trap",
    "gold_sql": "GOLD",
    "trap_sql": "TRAP",
    "checks": {"value_range": [{"column": "n", "min": 10, "max": 10}]},
}


def _raising_executor(exc: Exception, gold_df: pd.DataFrame):
    def run(sql: str) -> pd.DataFrame:
        if sql == "GOLD":
            return gold_df
        raise exc

    return run


def test_trap_rejected_by_executor_counts_as_caught():
    gold_df = pd.DataFrame({"n": [10]})
    ex = _raising_executor(FakeRejection("missing filter"), gold_df)
    [res] = run_eval.run_gold([TRAP_PROMPT], ex, rejections=(FakeRejection,))
    assert res.passed, res.to_dict()
    assert "executor rejected trap: FakeRejection" in res.checks[-1].detail


def test_trap_that_errors_for_other_reasons_is_not_caught():
    gold_df = pd.DataFrame({"n": [10]})
    ex = _raising_executor(RuntimeError("syntax error"), gold_df)
    [res] = run_eval.run_gold([TRAP_PROMPT], ex, rejections=(FakeRejection,))
    assert not res.passed
    assert "trap SQL errored" in res.checks[-1].detail


def test_trap_that_passes_checks_fails_the_prompt():
    gold_df = pd.DataFrame({"n": [10]})
    [res] = run_eval.run_gold([TRAP_PROMPT], lambda sql: gold_df, rejections=())
    assert not res.passed
    assert res.checks[-1].detail == "trap SQL passes the checks"


def test_default_rejections_are_spa_errors():
    from spa.errors import ContractViolation, UnsafeSQLError

    assert set(run_eval._rejection_types()) == {ContractViolation, UnsafeSQLError}


# ------------------------------------------------------------------ end-to-end on a temp DB


@pytest.fixture(scope="module")
def demo_home(tmp_path_factory):
    home = tmp_path_factory.mktemp("spa_home")
    mp = pytest.MonkeyPatch()
    mp.setenv("SPA_HOME", str(home))
    mp.delenv("SPA_DEMO_DB", raising=False)
    from spa.data.generate import write_warehouse
    from spa.paths import demo_db

    write_warehouse(demo_db())
    yield home
    mp.undo()


def _checks(card, prompt_id):
    [res] = [r for r in card["results"] if r["id"] == prompt_id]
    return {c["name"]: c for c in res["checks"]}


def test_gold_mode_passes_through_real_executor(demo_home):
    assert run_eval.main(["--mode", "gold"]) == 0
    card = json.loads((demo_home / "output" / "eval" / "scorecard_gold.json").read_text())
    assert card["executor"] == "spa.sql.executor"
    assert card["failed"] == 0 and card["total"] >= 12
    assert (demo_home / "output" / "eval" / "scorecard_gold.md").exists()
    trap = _checks(card, "volume_2025_test_filter")["trap_caught"]
    assert trap["passed"] and "ContractViolation" in trap["detail"]
    literal = _checks(card, "chat_transfer_rate_literal")["trap_caught"]
    assert literal["passed"] and "value_range:transfer_rate" in literal["detail"]
    assert _checks(card, "rca_fcr_drop_august")["ground_truth_id"]["passed"]


def test_executor_rejects_missing_mandatory_filter(demo_home):
    from spa.errors import ContractViolation

    run_sql, label = run_eval.get_executor("spa")
    assert label == "spa.sql.executor"
    with pytest.raises(ContractViolation):
        run_sql("SELECT COUNT(*) AS n FROM contacts c")


def test_executor_bypasses_result_cache(demo_home):
    """A wrong-case literal must not be served the cached result of the right-case query."""
    run_sql, _ = run_eval.get_executor("spa")
    base = "SELECT COUNT(*) AS n FROM contacts c WHERE c.is_test = FALSE AND c.channel = "
    assert int(run_sql(base + "'chat'")["n"].iloc[0]) > 0
    assert int(run_sql(base + "'Chat'")["n"].iloc[0]) == 0


def test_gold_mode_fallback_executor(demo_home, tmp_path):
    assert run_eval.main(["--mode", "gold", "--executor", "duckdb", "--out", str(tmp_path)]) == 0


def test_answers_mode_end_to_end(demo_home, tmp_path):
    prompts = {p["id"]: p for p in run_eval.load_golden()}
    good = prompts["fcr_2025"]
    trap = prompts["volume_2025_test_filter"]
    lines = [
        {"id": good["id"], "sql": good["gold_sql"], "answer": "FCR was 70.6%"},
        {"id": trap["id"], "sql": trap["trap_sql"], "answer": "77,676 contacts"},
    ]
    answers = tmp_path / "answers.jsonl"
    answers.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    rc = run_eval.main(
        [
            "--mode",
            "answers",
            "--answers",
            str(answers),
            "--ids",
            f"{good['id']},{trap['id']}",
            "--out",
            str(tmp_path),
        ]
    )
    assert rc == 1
    card = json.loads((tmp_path / "scorecard_answers.json").read_text())
    by_id = {r["id"]: r["passed"] for r in card["results"]}
    assert by_id == {good["id"]: True, trap["id"]: False}
    match = _checks(card, trap["id"])["result_match"]
    assert "rejected by executor" in match["detail"]


def test_main_usage_errors(tmp_path):
    assert run_eval.main(["--mode", "answers", "--out", str(tmp_path)]) == 2
    assert run_eval.main(["--golden", str(tmp_path / "missing.yaml")]) == 2
