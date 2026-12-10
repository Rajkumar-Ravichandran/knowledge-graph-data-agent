from __future__ import annotations

import pandas as pd

from spa.evals import runner


def test_gold_sql_exception_text_is_not_written_to_eval_results(monkeypatch, graph):
    def failing_gold(*_args, **_kwargs):
        raise RuntimeError("warehouse rejected request: synthetic-eval-secret")

    monkeypatch.setattr(runner, "run_sql", failing_gold)

    result = runner.run_sql_suite(
        graph,
        [
            {
                "id": "credential-error",
                "question": "q",
                "gold_sql": "SELECT 1",
                "expect": {"metrics": ["metric"]},
            }
        ],
        lambda *_args: "SELECT 1",
    )

    assert result.items == [
        {"id": "credential-error", "pass": False, "error": "gold: RuntimeError"}
    ]
    assert "synthetic-eval-secret" not in repr(result.items)


def test_agent_exception_text_is_not_written_to_eval_results(monkeypatch, graph):
    monkeypatch.setattr(
        runner,
        "run_sql",
        lambda *_args, **_kwargs: type("Result", (), {"df": pd.DataFrame({"metric": [1]})})(),
    )

    def failing_agent(_question, _graph):
        raise RuntimeError("request failed with api_key=synthetic-eval-secret")

    result = runner.run_sql_suite(
        graph,
        [
            {
                "id": "credential-error",
                "question": "q",
                "gold_sql": "SELECT 1",
                "expect": {"metrics": ["metric"]},
            }
        ],
        failing_agent,
    )

    assert result.items == [
        {"id": "credential-error", "pass": False, "error": "agent: RuntimeError"}
    ]
    assert "synthetic-eval-secret" not in repr(result.items)


def test_agent_sql_exception_text_is_not_written_to_eval_results(monkeypatch, graph):
    calls = 0

    def run_sql(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return type("Result", (), {"df": pd.DataFrame({"metric": [1]})})()
        raise RuntimeError("query failed: synthetic-eval-secret")

    monkeypatch.setattr(runner, "run_sql", run_sql)

    result = runner.run_sql_suite(
        graph,
        [
            {
                "id": "credential-error",
                "question": "q",
                "gold_sql": "SELECT 1",
                "expect": {"metrics": ["metric"]},
            }
        ],
        lambda *_args: "SELECT 1",
    )

    assert result.items == [
        {"id": "credential-error", "pass": False, "error": "agent: RuntimeError"}
    ]
    assert "synthetic-eval-secret" not in repr(result.items)


def test_rca_exception_text_is_not_written_to_eval_results(monkeypatch):
    monkeypatch.setattr(
        runner,
        "run_rca",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("remote request rejected: synthetic-eval-secret")
        ),
    )

    result = runner.run_rca_suite(
        None,
        [{"id": "credential-error", "metric": "m", "baseline": [1], "current": [2]}],
    )

    assert result.items == [{"id": "credential-error", "pass": False, "error": "RuntimeError"}]
    assert "synthetic-eval-secret" not in repr(result.items)
