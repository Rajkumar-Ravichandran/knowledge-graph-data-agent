from __future__ import annotations

import json
from types import SimpleNamespace

import pandas as pd
import pytest

from spa.evals import local_ollama, skill_ablation


class FakeClient:
    def require_installed_model(self, _model):
        return None


def test_load_skill_text_accepts_repo_skill_and_returns_relative_name():
    text, name = skill_ablation.load_skill_text()

    assert text.startswith("---\nname: sql\n")
    assert name == "sql/SKILL.md"


def test_load_skill_text_rejects_files_outside_skill_root(tmp_path):
    external_skill = tmp_path / "SKILL.md"
    external_skill.write_text("private prompt", encoding="utf-8")

    with pytest.raises(local_ollama.LocalModelError, match="inside the repository skills"):
        skill_ablation.load_skill_text(external_skill)


def test_filter_sql_ready_prompts_excludes_questions_before_sql_generation(monkeypatch):
    prompts = [
        {"id": "ready", "question": "known metric"},
        {"id": "needs_clarification", "question": "ambiguous metric"},
    ]

    def fake_resolve(question, _graph):
        reasons = ["Which metric?"] if question == "ambiguous metric" else []
        return SimpleNamespace(needs_clarification=reasons, unavailable=[])

    monkeypatch.setattr(skill_ablation, "resolve", fake_resolve)

    eligible, excluded = skill_ablation._filter_sql_ready_prompts(prompts, object())

    assert [prompt["id"] for prompt in eligible] == ["ready"]
    assert excluded == [{"id": "needs_clarification", "reasons": ["Which metric?"]}]


def test_run_skill_ablation_writes_paired_case_results(tmp_path, monkeypatch):
    prompts = [
        {
            "id": "case_one",
            "question": "Question one",
            "tier": 2,
            "category": "single_metric",
            "gold_sql": "SELECT 1 AS value",
            "checks": {},
        },
        {
            "id": "case_two",
            "question": "Question two",
            "tier": 3,
            "category": "segmented",
            "gold_sql": "SELECT 1 AS value",
            "checks": {},
        },
    ]
    monkeypatch.setattr(skill_ablation.run_eval, "load_golden", lambda _path: prompts)
    monkeypatch.setattr(
        skill_ablation,
        "load_graph",
        lambda: SimpleNamespace(nodes={"metric": object()}, errors=[]),
    )
    monkeypatch.setattr(
        skill_ablation,
        "resolve",
        lambda *_args: SimpleNamespace(needs_clarification=[], unavailable=[]),
    )
    monkeypatch.setattr(
        skill_ablation.run_eval,
        "get_executor",
        lambda _name: (
            lambda sql: pd.DataFrame({"value": [0 if "SELECT 0" in sql else 1]}),
            "test executor",
        ),
    )

    generation_settings = []

    def fake_generate_record(
        prompt,
        _graph,
        _client,
        model,
        run_output,
        skill_context=None,
        *,
        temperature,
        seed,
    ):
        generation_settings.append((temperature, seed))
        is_first = prompt["id"] == "case_one"
        sql = (
            "SELECT 1 AS value"
            if skill_context is not None or not is_first
            else "SELECT 0 AS value"
        )
        return {"id": prompt["id"], "sql": sql, "answer": "result", "model": model}

    monkeypatch.setattr(skill_ablation.local_ollama, "generate_record", fake_generate_record)
    golden = tmp_path / "golden.yaml"
    golden.write_text("prompts: []\n", encoding="utf-8")
    client = FakeClient()
    progress = []

    summary, run_dir = skill_ablation.run_skill_ablation(
        "local-test-model",
        golden=golden,
        out_dir=tmp_path / "results",
        client=client,
        on_progress=lambda *event: progress.append(event),
    )

    assert summary["cases"] == 2
    assert summary["baseline_passed"] == 1
    assert summary["with_skill_passed"] == 2
    assert summary["wins"] == 1
    assert summary["losses"] == 0
    assert summary["ties"] == 1
    assert summary["by_category"]["single_metric"]["wins"] == 1
    assert (run_dir / "baseline" / "answers.jsonl").is_file()
    assert (run_dir / "with-skill" / "answers.jsonl").is_file()
    comparison = json.loads((run_dir / "comparison.json").read_text())
    assert comparison["pass_rate_delta"] == 0.5
    assert comparison["run_id"] == run_dir.name
    assert "1 wins, 0 losses, 1 ties" in (run_dir / "comparison.md").read_text()
    assert [event[:2] for event in progress] == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert summary["model_settings"] == {"temperature": 0.0, "thinking": False, "seed": 42}
    assert generation_settings == [(0.0, 42)] * 4


def test_repeated_skill_ablation_pairs_each_seed_and_aggregates_seed_effects(tmp_path, monkeypatch):
    prompts = [
        {
            "id": "case_one",
            "question": "Question one",
            "tier": 2,
            "category": "single_metric",
            "gold_sql": "SELECT 1 AS value",
            "checks": {},
        },
        {
            "id": "case_two",
            "question": "Question two",
            "tier": 3,
            "category": "segmented",
            "gold_sql": "SELECT 1 AS value",
            "checks": {},
        },
    ]
    monkeypatch.setattr(skill_ablation.run_eval, "load_golden", lambda _path: prompts)
    monkeypatch.setattr(
        skill_ablation,
        "load_graph",
        lambda: SimpleNamespace(nodes={"metric": object()}, errors=[]),
    )
    monkeypatch.setattr(
        skill_ablation,
        "resolve",
        lambda *_args: SimpleNamespace(needs_clarification=[], unavailable=[]),
    )
    monkeypatch.setattr(
        skill_ablation.run_eval,
        "get_executor",
        lambda _name: (
            lambda sql: pd.DataFrame({"value": [0 if "SELECT 0" in sql else 1]}),
            "test executor",
        ),
    )
    calls = []

    def fake_generate_record(
        prompt,
        _graph,
        _client,
        model,
        _output,
        skill_context=None,
        *,
        temperature,
        seed,
    ):
        with_skill = skill_context is not None
        calls.append((seed, prompt["id"], with_skill, temperature))
        if seed == 10:
            passed = not (with_skill and prompt["id"] == "case_one")
        else:
            passed = with_skill or prompt["id"] == "case_two"
        return {
            "id": prompt["id"],
            "sql": "SELECT 1 AS value" if passed else "SELECT 0 AS value",
            "answer": "result",
            "model": model,
        }

    monkeypatch.setattr(skill_ablation.local_ollama, "generate_record", fake_generate_record)
    golden = tmp_path / "golden.yaml"
    golden.write_text("prompts: []\n", encoding="utf-8")
    progress = []

    summary, run_dir = skill_ablation.run_skill_ablation(
        "local-test-model",
        golden=golden,
        out_dir=tmp_path / "results",
        client=FakeClient(),
        on_progress=lambda *event: progress.append(event),
        repetitions=2,
        temperature=0.2,
        seed=10,
    )

    assert summary["replicates"] == 2
    assert summary["pass_rate_delta_mean"] == pytest.approx(0.0)
    assert [row["pass_rate_delta"] for row in summary["seed_results"]] == [-0.5, 0.5]
    assert summary["pass_rate_delta_ci_95"] is None
    assert summary["prompt_and_seed_bootstrap_ci_95"] is None
    assert {row["seed"] for row in summary["seed_results"]} == {10, 11}
    assert {call[0] for call in calls} == {10, 11}
    assert all(call[3] == 0.2 for call in calls)
    assert len(calls) == 8
    assert [event[:2] for event in progress] == [(i, 8) for i in range(1, 9)]
    assert {event[3] for event in progress} == {
        "seed 10 baseline",
        "seed 10 with-skill",
        "seed 11 baseline",
        "seed 11 with-skill",
    }
    assert (run_dir / "comparison.json").is_file()
    assert "at least 10 seeds are required" in (run_dir / "comparison.md").read_text()
    assert (
        "at least 10 prompts and 10 seeds are required" in (run_dir / "comparison.md").read_text()
    )


def test_prompt_and_seed_bootstrap_resamples_both_axes_deterministically():
    summaries = []
    for seed in range(10, 20):
        case_results = []
        for index in range(12):
            baseline_passed = index % 2 == 0
            with_skill_passed = baseline_passed or (index % 3 == 1 and seed % 2 == 0)
            outcome = (
                "win"
                if with_skill_passed and not baseline_passed
                else "loss"
                if baseline_passed and not with_skill_passed
                else "tie"
            )
            case_results.append(
                {
                    "id": f"case-{index}",
                    "baseline_passed": baseline_passed,
                    "with_skill_passed": with_skill_passed,
                    "outcome": outcome,
                }
            )
        baseline_passed = sum(case["baseline_passed"] for case in case_results)
        with_skill_passed = sum(case["with_skill_passed"] for case in case_results)
        wins = sum(case["outcome"] == "win" for case in case_results)
        losses = sum(case["outcome"] == "loss" for case in case_results)
        ties = len(case_results) - wins - losses
        summaries.append(
            {
                "model": "local-model",
                "model_metadata": {"digest": "model-digest"},
                "skill": "sql/SKILL.md",
                "skill_sha256": "skill-digest",
                "golden_sha256": "golden-digest",
                "cases": len(case_results),
                "case_results": case_results,
                "model_settings": {"temperature": 0.2, "thinking": False, "seed": seed},
                "baseline_passed": baseline_passed,
                "with_skill_passed": with_skill_passed,
                "baseline_pass_rate": baseline_passed / len(case_results),
                "with_skill_pass_rate": with_skill_passed / len(case_results),
                "pass_rate_delta": (with_skill_passed - baseline_passed) / len(case_results),
                "wins": wins,
                "losses": losses,
                "ties": ties,
                "run_id": f"run-{seed}",
            }
        )

    first = skill_ablation.aggregate_replicates(summaries, bootstrap_draws=500)
    second = skill_ablation.aggregate_replicates(summaries, bootstrap_draws=500)

    interval = first["prompt_and_seed_bootstrap_ci_95"]
    assert first == second
    assert first["schema_version"] == 3
    assert interval["method"] == "two-way percentile bootstrap over prompt IDs and paired run seeds"
    assert interval["prompts"] == 12
    assert interval["replicates"] == 10
    assert interval["lower_95"] <= first["pass_rate_delta_mean"] <= interval["upper_95"]
    assert "does not establish external validity" in interval["scope"]
    markdown = skill_ablation._render_repeated_markdown(first)
    assert "Prompt-and-seed 95% interval:" in markdown


def test_seed_level_interval_requires_ten_replicates_and_resamples_runs():
    summaries = []
    for seed in range(10, 20):
        delta = -0.5 if seed % 2 == 0 else 0.5
        summaries.append(
            {
                "model": "local-model",
                "model_metadata": {"digest": "model-digest"},
                "skill": "sql/SKILL.md",
                "skill_sha256": "skill-digest",
                "golden_sha256": "golden-digest",
                "cases": 2,
                "case_results": [
                    {
                        "id": "case-one",
                        "baseline_passed": delta < 0,
                        "with_skill_passed": delta > 0,
                        "outcome": "loss" if delta < 0 else "win",
                    },
                    {
                        "id": "case-two",
                        "baseline_passed": delta > 0,
                        "with_skill_passed": delta > 0,
                        "outcome": "tie",
                    },
                ],
                "model_settings": {"temperature": 0.2, "thinking": False, "seed": seed},
                "baseline_passed": 1,
                "with_skill_passed": 0 if delta < 0 else 2,
                "baseline_pass_rate": 0.5,
                "with_skill_pass_rate": 0.5 + delta,
                "pass_rate_delta": delta,
                "wins": 1 if delta > 0 else 0,
                "losses": 1 if delta < 0 else 0,
                "ties": 1,
                "run_id": f"run-{seed}",
            }
        )

    report = skill_ablation.aggregate_replicates(summaries, bootstrap_draws=200)

    assert report["model_metadata"] == {"digest": "model-digest"}
    assert report["pass_rate_delta_mean"] == pytest.approx(0.0)
    assert report["pass_rate_delta_ci_95"]["lower_95"] == pytest.approx(-0.3)
    assert report["pass_rate_delta_ci_95"]["upper_95"] == pytest.approx(0.3)
    assert report["runs"] == [f"run-{seed}" for seed in range(10, 20)]


def test_replicate_aggregation_rejects_changed_prompt_ids():
    base = {
        "model": "local-model",
        "skill": "sql/SKILL.md",
        "skill_sha256": "skill-digest",
        "golden_sha256": "golden-digest",
        "cases": 1,
        "case_results": [{"id": "case-one"}],
        "model_settings": {"seed": 1},
    }
    second = {
        **base,
        "case_results": [{"id": "case-two"}],
        "model_settings": {"seed": 2},
    }

    with pytest.raises(ValueError, match="same ordered prompt IDs"):
        skill_ablation.aggregate_replicates([base, second])


def test_replicate_aggregation_rejects_changed_non_seed_model_settings():
    base = {
        "model": "local-model",
        "skill": "sql/SKILL.md",
        "skill_sha256": "skill-digest",
        "golden_sha256": "golden-digest",
        "cases": 1,
        "case_results": [{"id": "case-one"}],
        "model_settings": {"temperature": 0.2, "thinking": False, "seed": 1},
    }
    second = {
        **base,
        "model_settings": {"temperature": 0.8, "thinking": False, "seed": 2},
    }

    with pytest.raises(ValueError, match="same non-seed model settings"):
        skill_ablation.aggregate_replicates([base, second])


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("with_skill_pass_rate", 1.5, "pass rates must be finite values from 0 to 1"),
        ("pass_rate_delta", float("nan"), "pass-rate changes must be finite"),
        ("pass_rate_delta", 0.25, "must match the pass-rate difference"),
        ("wins", 2, "paired outcomes must sum to the case count"),
    ],
)
def test_replicate_aggregation_rejects_invalid_score_data(field, value, message):
    base = {
        "model": "local-model",
        "model_metadata": None,
        "skill": "sql/SKILL.md",
        "skill_sha256": "skill-digest",
        "golden_sha256": "golden-digest",
        "cases": 2,
        "case_results": [
            {
                "id": "case-one",
                "baseline_passed": False,
                "with_skill_passed": True,
                "outcome": "win",
            },
            {
                "id": "case-two",
                "baseline_passed": True,
                "with_skill_passed": True,
                "outcome": "tie",
            },
        ],
        "model_settings": {"temperature": 0.2, "thinking": False, "seed": 1},
        "baseline_passed": 1,
        "with_skill_passed": 2,
        "baseline_pass_rate": 0.5,
        "with_skill_pass_rate": 1.0,
        "pass_rate_delta": 0.5,
        "wins": 1,
        "losses": 0,
        "ties": 1,
        "run_id": "run-one",
    }
    second = {
        **base,
        "model_settings": {"temperature": 0.2, "thinking": False, "seed": 2},
        "run_id": "run-two",
    }
    second[field] = value

    with pytest.raises(ValueError, match=message):
        skill_ablation.aggregate_replicates([base, second])


def test_replicate_aggregation_rejects_duplicate_run_ids():
    base = {
        "model": "local-model",
        "skill": "sql/SKILL.md",
        "skill_sha256": "skill-digest",
        "golden_sha256": "golden-digest",
        "cases": 1,
        "case_results": [
            {
                "id": "case-one",
                "baseline_passed": False,
                "with_skill_passed": False,
                "outcome": "tie",
            }
        ],
        "model_settings": {"seed": 1},
        "baseline_passed": 0,
        "with_skill_passed": 0,
        "baseline_pass_rate": 0.0,
        "with_skill_pass_rate": 0.0,
        "pass_rate_delta": 0.0,
        "wins": 0,
        "losses": 0,
        "ties": 1,
        "run_id": "same-run",
    }
    second = {**base, "model_settings": {"seed": 2}}

    with pytest.raises(ValueError, match="run IDs must be unique"):
        skill_ablation.aggregate_replicates([base, second])


def test_replicate_aggregation_rejects_non_object_model_settings():
    base = {
        "model": "local-model",
        "skill": "sql/SKILL.md",
        "skill_sha256": "skill-digest",
        "golden_sha256": "golden-digest",
        "cases": 1,
        "case_results": [{"id": "case-one"}],
        "model_settings": {"seed": 1},
    }
    second = {**base, "model_settings": None}

    with pytest.raises(ValueError, match="model_settings must be an object"):
        skill_ablation.aggregate_replicates([base, second])


def test_repeated_skill_ablation_requires_sampling_temperature(tmp_path):
    with pytest.raises(local_ollama.LocalModelError, match="temperature above 0"):
        skill_ablation.run_skill_ablation(
            "local-test-model", out_dir=tmp_path, repetitions=2, temperature=0
        )


@pytest.mark.parametrize(
    "options",
    [
        {"repetitions": 0},
        {"repetitions": 51},
        {"repetitions": True},
        {"seed": -1},
        {"seed": 2**31 - 1, "repetitions": 2},
        {"temperature": float("nan")},
    ],
)
def test_skill_ablation_rejects_invalid_sampling_designs(tmp_path, options):
    with pytest.raises(local_ollama.LocalModelError):
        skill_ablation.run_skill_ablation("local-test-model", out_dir=tmp_path, **options)


@pytest.mark.parametrize(
    "graph",
    [
        SimpleNamespace(nodes={}, errors=[]),
        SimpleNamespace(nodes={"metric": object()}, errors=[("metric.md", "invalid YAML")]),
    ],
)
def test_skill_ablation_stops_before_writing_when_graph_is_empty_or_incomplete(
    tmp_path, monkeypatch, graph
):
    prompt = {
        "id": "case_one",
        "question": "Question one",
        "tier": 2,
        "category": "single_metric",
        "gold_sql": "SELECT 1 AS value",
        "checks": {},
    }
    output = tmp_path / "results"
    monkeypatch.setattr(skill_ablation.run_eval, "load_golden", lambda _path: [prompt])
    monkeypatch.setattr(skill_ablation, "load_graph", lambda: graph)

    with pytest.raises(local_ollama.LocalModelError, match="empty or has load errors"):
        skill_ablation.run_skill_ablation("local-test-model", out_dir=output, client=FakeClient())

    assert not output.exists()


def test_run_skill_ablation_checkpoints_completed_records_on_model_error(tmp_path, monkeypatch):
    prompt = {
        "id": "case_one",
        "question": "Question one",
        "tier": 2,
        "category": "single_metric",
        "gold_sql": "SELECT 1 AS value",
        "checks": {},
    }
    monkeypatch.setattr(skill_ablation.run_eval, "load_golden", lambda _path: [prompt])
    monkeypatch.setattr(
        skill_ablation,
        "load_graph",
        lambda: SimpleNamespace(nodes={"metric": object()}, errors=[]),
    )
    monkeypatch.setattr(
        skill_ablation,
        "resolve",
        lambda *_args: SimpleNamespace(needs_clarification=[], unavailable=[]),
    )

    def fail_with_skill(
        _prompt,
        _graph,
        _client,
        _model,
        _output,
        skill_context=None,
        *,
        temperature,
        seed,
    ):
        if skill_context is not None:
            raise RuntimeError("simulated local model failure")
        return {"id": "case_one", "sql": "SELECT 1 AS value"}

    monkeypatch.setattr(skill_ablation.local_ollama, "generate_record", fail_with_skill)
    golden = tmp_path / "golden.yaml"
    golden.write_text("prompts: []\n", encoding="utf-8")
    output = tmp_path / "partial"

    with pytest.raises(RuntimeError, match="simulated local model failure"):
        skill_ablation.run_skill_ablation(
            "local-test-model",
            golden=golden,
            out_dir=output,
            client=FakeClient(),
        )

    run_dir = next(output.iterdir())
    records = (run_dir / "baseline" / "answers.jsonl").read_text(encoding="utf-8")
    assert json.loads(records.splitlines()[0])["id"] == "case_one"
    assert not (run_dir / "with-skill" / "answers.jsonl").exists()


def test_run_skill_ablation_rejects_non_sql_only_selection(monkeypatch, tmp_path):
    monkeypatch.setattr(skill_ablation.run_eval, "load_golden", lambda _path: [{"id": "def_only"}])
    with pytest.raises(local_ollama.LocalModelError, match="No SQL golden prompts"):
        skill_ablation.run_skill_ablation(
            "local-test-model",
            golden=tmp_path / "golden.yaml",
            out_dir=tmp_path / "results",
            client=FakeClient(),
        )
