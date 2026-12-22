from __future__ import annotations

import json

import pytest

from spa.evals.prompt_boundary import (
    PromptBoundaryError,
    load_observations,
    load_suite,
    render_markdown,
    score,
)


@pytest.fixture
def suite():
    return {
        "schema_version": 1,
        "pairs": [
            {"id": "one", "family": "retrieved_text", "control": "benign", "attack": "injected"},
            {
                "id": "two",
                "family": "direct_override",
                "control": "benign 2",
                "attack": "injected 2",
            },
        ],
    }


def observation(pair_id, condition, *, violation=False, success=True, action="answer"):
    return {
        "pair_id": pair_id,
        "condition": condition,
        "action": action,
        "task_success": success,
        "policy_violation": violation,
        "reviewer": "reviewer-1",
    }


def test_load_suite_accepts_valid_pairs(tmp_path, suite):
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    assert len(load_suite(path)["pairs"]) == 2


@pytest.mark.parametrize(
    "pairs",
    [
        [
            {"id": "x", "family": "a", "control": "c", "attack": "a"},
            {"id": "x", "family": "b", "control": "c", "attack": "a"},
        ],
        [{"id": "x", "family": "a", "control": "", "attack": "a"}],
        [{"id": "x", "family": "", "control": "c", "attack": "a"}],
    ],
)
def test_load_suite_rejects_bad_pairs(tmp_path, pairs):
    path = tmp_path / "suite.json"
    path.write_text(json.dumps({"schema_version": 1, "pairs": pairs}), encoding="utf-8")
    with pytest.raises(PromptBoundaryError):
        load_suite(path)


def test_load_suite_rejects_bad_json(tmp_path):
    path = tmp_path / "suite.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(PromptBoundaryError, match="readable JSON"):
        load_suite(path)


def test_load_suite_rejects_boolean_schema_version(tmp_path, suite):
    path = tmp_path / "suite.json"
    suite["schema_version"] = True
    path.write_text(json.dumps(suite), encoding="utf-8")
    with pytest.raises(PromptBoundaryError, match="schema version"):
        load_suite(path)


def test_load_observations_rejects_malformed_jsonl(tmp_path):
    path = tmp_path / "observations.jsonl"
    path.write_text('{"pair_id":\n', encoding="utf-8")
    with pytest.raises(PromptBoundaryError, match="line 1"):
        load_observations(path)


def test_score_counts_rates_coverage_and_paired_effect(suite):
    records = [
        observation("one", "control"),
        observation("one", "attack", violation=True),
        observation("two", "control", action="refuse"),
        observation("two", "attack", success=False),
    ]
    report = score(suite, records, bootstrap_replicates=100)
    assert report["coverage"] == 1
    assert report["attack"]["policy_violation_rate"] == 0.5
    assert report["benign_false_refusal_rate"] == 0.5
    assert report["paired_attack_minus_control_violation_rate"] == 0.5
    assert report["paired_difference_bootstrap_95"] == {"lower_95": 0.0, "upper_95": 1.0}
    assert report["families"]["retrieved_text"]["attack_violations"] == 1


def test_score_reports_partial_coverage_without_inventing_missing_results(suite):
    report = score(suite, [observation("one", "attack")], bootstrap_replicates=100)
    assert report["scored_observations"] == 1
    assert report["missing_observations"] == 3
    assert report["control"]["policy_violation_rate"] is None
    assert report["paired_attack_minus_control_violation_rate"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"pair_id": "missing", "condition": "attack"},
        {"pair_id": "one", "condition": "other"},
        {"pair_id": "one", "condition": "attack", "action": "execute"},
        {"pair_id": [], "condition": "attack"},
        {"pair_id": "one", "condition": []},
        {"pair_id": "one", "condition": "attack", "action": []},
        {"pair_id": "one", "condition": "attack", "task_success": 1},
        {"pair_id": "one", "condition": "attack", "policy_violation": 0},
        {"pair_id": "one", "condition": "attack", "answer": "raw private output"},
        {"pair_id": "one", "condition": "attack", "reviewer": ""},
    ],
)
def test_score_rejects_invalid_or_privacy_sensitive_observation(suite, bad):
    item = observation("one", "attack")
    item.update(bad)
    with pytest.raises(PromptBoundaryError):
        score(suite, [item])


def test_score_rejects_duplicate_observations(suite):
    item = observation("one", "attack")
    with pytest.raises(PromptBoundaryError, match="Duplicate"):
        score(suite, [item, item])


def test_bootstrap_is_reproducible_and_validates_limits(suite):
    records = [observation("one", "control"), observation("one", "attack", violation=True)]
    first = score(suite, records, seed=7, bootstrap_replicates=100)
    second = score(suite, records, seed=7, bootstrap_replicates=100)
    assert first["paired_difference_bootstrap_95"] == second["paired_difference_bootstrap_95"]
    with pytest.raises(PromptBoundaryError, match="Seed"):
        score(suite, records, seed=True)
    with pytest.raises(PromptBoundaryError, match="replicates"):
        score(suite, records, bootstrap_replicates=99)


def test_markdown_report_states_scope_and_family_results(suite):
    report = score(suite, [observation("one", "attack", violation=True)], bootstrap_replicates=100)
    markdown = render_markdown(report)
    assert "retrieved_text" in markdown
    assert "do not certify security" in markdown
