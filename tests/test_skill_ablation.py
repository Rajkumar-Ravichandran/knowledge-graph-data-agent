from __future__ import annotations

import json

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
    monkeypatch.setattr(skill_ablation.local_ollama, "load_graph", lambda: object())
    monkeypatch.setattr(
        skill_ablation.run_eval,
        "get_executor",
        lambda _name: (
            lambda sql: pd.DataFrame({"value": [0 if "SELECT 0" in sql else 1]}),
            "test executor",
        ),
    )

    def fake_generate_record(prompt, _graph, _client, model, run_output, skill_context=None):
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
    assert json.loads((run_dir / "comparison.json").read_text())["pass_rate_delta"] == 0.5
    assert "1 wins, 0 losses, 1 ties" in (run_dir / "comparison.md").read_text()
    assert [event[:2] for event in progress] == [(1, 4), (2, 4), (3, 4), (4, 4)]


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
    monkeypatch.setattr(skill_ablation.local_ollama, "load_graph", lambda: object())

    def fail_with_skill(_prompt, _graph, _client, _model, _output, skill_context=None):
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
