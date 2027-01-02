from __future__ import annotations

import json
import os
import subprocess
from datetime import date

import pytest

from spa import cli, kg
from spa.errors import SpaError
from spa.kg import history
from spa.kg.loader import Node


def _markdown(last_verified: str, source: str, body: str) -> str:
    return (
        "---\n"
        "id: fcr_rate\n"
        "title: First contact resolution\n"
        "type: metric\n"
        f"last_verified: {last_verified}\n"
        "related: []\n"
        "---\n"
        f"## Definition\n{body}\n\n## Source\n- `{source}`\n"
    )


def test_history_returns_commit_metadata_and_only_source_ids(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    path = repo / "knowledge_graph/core/metrics/fcr_rate.md"
    path.parent.mkdir(parents=True)
    path.write_text("working tree content is not returned", encoding="utf-8")
    rows = (
        "b" * 40
        + "\x002026-12-20T12:00:00+00:00\x00Update FCR definition\x00\x00\nM\x00knowledge_graph/core/metrics/fcr_rate.md\x00"
        + "a" * 40
        + "\x002026-12-01T12:00:00+00:00\x00Add FCR metric\x1b[31m\x00\x00\nA\x00knowledge_graph/core/metrics/fcr_rate.md\x00"
    )
    versions = {
        "b": _markdown("2026-12-19", "src-policy", "A changed definition."),
        "a": _markdown("2026-11-30", "src-generator", "An old definition."),
    }

    def fake_git(_repo, *args):
        if args[0] == "log" and "--before=" not in args:
            return rows
        if args[0] == "show":
            return versions[args[1].split(":", 1)[0][0]]
        if args[0] == "log":
            return (
                "a" * 40
                + "\x002026-12-01T12:00:00+00:00\x00Add FCR metric\x00\x00\nA\x00knowledge_graph/core/metrics/fcr_rate.md\x00"
            )
        raise AssertionError(args)

    monkeypatch.setattr(history, "_git", fake_git)
    report = history.node_history(path, repo=repo)

    assert [item["commit"][:1] for item in report["history"]] == ["b", "a"]
    assert report["history"][0]["source_ids"] == ["src-policy"]
    assert report["history"][1]["last_verified"] == "2026-11-30"
    assert report["history"][1]["subject"] == "Add FCR metric[31m"
    assert "A changed definition." not in json.dumps(report)
    assert report["history_truncated"] is False


def test_history_marks_truncation_at_requested_limit(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    path = repo / "knowledge_graph/core/metrics/fcr_rate.md"
    path.parent.mkdir(parents=True)
    path.write_text("current", encoding="utf-8")
    rows = (
        "b" * 40
        + "\x002026-12-20T12:00:00+00:00\x00Newest\x00\x00\nM\x00knowledge_graph/core/metrics/fcr_rate.md\x00"
        + "a" * 40
        + "\x002026-12-01T12:00:00+00:00\x00Older\x00\x00\nA\x00knowledge_graph/core/metrics/fcr_rate.md\x00"
    )
    monkeypatch.setattr(history, "_git", lambda _repo, *args: rows if args[0] == "log" else "")

    report = history.node_history(path, repo=repo, limit=1)

    assert len(report["history"]) == 1
    assert report["history_truncated"] is True


def test_as_of_uses_snapshot_query_independent_of_history_limit(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    path = repo / "knowledge_graph/core/metrics/fcr_rate.md"
    path.parent.mkdir(parents=True)
    path.write_text("current", encoding="utf-8")
    calls: list[tuple[str, ...]] = []
    old = "a" * 40
    recent = "b" * 40
    rows = (
        recent
        + "\x002026-12-20T12:00:00+00:00\x00Recent version\x00\x00\nM\x00knowledge_graph/core/metrics/fcr_rate.md\x00"
        + old
        + "\x002026-10-31T12:00:00+00:00\x00Old version\x00\x00\nA\x00knowledge_graph/core/metrics/fcr_rate.md\x00"
    )

    def fake_git(_repo, *args):
        calls.append(args)
        if args[0] == "show":
            return _markdown("2026-10-30", "src-policy", "Old version.")
        return rows

    monkeypatch.setattr(history, "_git", fake_git)
    report = history.node_history(path, repo=repo, as_of=date(2026, 11, 1), limit=1)

    assert report["snapshot"]["commit"] == old
    assert report["snapshot"]["source_ids"] == ["src-policy"]
    assert any("--max-count=2" in call for call in calls)
    assert any("--max-count=2" not in call for call in calls if call[0] == "log")


def test_as_of_date_uses_utc_not_host_timezone(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    path = repo / "knowledge_graph/core/metrics/fcr_rate.md"
    path.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "History Test"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "history-test@example.invalid"],
        check=True,
    )
    path.write_text(_markdown("2026-12-31", "src-policy", "Boundary definition."), encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", str(path)], check=True)
    commit_env = {
        **os.environ,
        "GIT_AUTHOR_DATE": "2027-01-01T00:30:00+01:00",
        "GIT_COMMITTER_DATE": "2027-01-01T00:30:00+01:00",
    }
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "UTC boundary"],
        check=True,
        capture_output=True,
        env=commit_env,
    )
    monkeypatch.setenv("TZ", "Asia/Kolkata")

    report = history.node_history(path, repo=repo, as_of=date(2026, 12, 31))

    assert report["snapshot"] is not None
    assert report["snapshot"]["source_ids"] == ["src-policy"]
    assert "requested UTC date" in report["date_semantics"]


def test_history_rejects_external_paths_and_limits(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("x", encoding="utf-8")

    with pytest.raises(SpaError, match="outside"):
        history.node_history(outside, repo=repo)
    with pytest.raises(SpaError, match="limit"):
        history.node_history(outside, repo=repo, limit=101)


def test_history_reads_real_git_objects_without_returning_node_body(tmp_path):
    repo = tmp_path / "repo"
    path = repo / "knowledge_graph/core/metrics/fcr_rate.md"
    path.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "History Test"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "history-test@example.invalid"],
        check=True,
    )
    for verified, source, body in [
        ("2026-11-30", "src-generator", "Old definition."),
        ("2026-12-19", "src-policy", "Current definition."),
    ]:
        path.write_text(_markdown(verified, source, body), encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", str(path)], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-m", f"record {source}"],
            check=True,
            capture_output=True,
        )

    report = history.node_history(path, repo=repo)

    assert len(report["history"]) == 2
    assert report["history"][0]["source_ids"] == ["src-policy"]
    assert report["history"][1]["source_ids"] == ["src-generator"]
    assert "Current definition" not in json.dumps(report)


def test_history_follows_renamed_node_and_resolves_as_of_before_rename(tmp_path):
    repo = tmp_path / "repo"
    old_path = repo / "knowledge_graph/core/metrics/fcr.md"
    new_path = repo / "knowledge_graph/core/metrics/first_contact_resolution.md"
    old_path.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "History Test"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "history-test@example.invalid"],
        check=True,
    )

    def commit(path, verified, source, message, when):
        path.write_text(
            _markdown(verified, source, f"Private body for {source}."), encoding="utf-8"
        )
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        env = {
            **os.environ,
            "GIT_AUTHOR_DATE": when,
            "GIT_COMMITTER_DATE": when,
        }
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-m", message],
            check=True,
            capture_output=True,
            env=env,
        )

    commit(old_path, "2026-12-01", "src-old", "add node", "2026-12-01T12:00:00+00:00")
    new_path.parent.mkdir(parents=True, exist_ok=True)
    old_path.rename(new_path)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    rename_env = {
        **os.environ,
        "GIT_AUTHOR_DATE": "2026-12-10T12:00:00+00:00",
        "GIT_COMMITTER_DATE": "2026-12-10T12:00:00+00:00",
    }
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "rename node"],
        check=True,
        capture_output=True,
        env=rename_env,
    )
    commit(new_path, "2026-12-20", "src-current", "update node", "2026-12-20T12:00:00+00:00")

    report = history.node_history(new_path, repo=repo, as_of=date(2026, 12, 5))

    assert [entry["source_ids"] for entry in report["history"]] == [
        ["src-current"],
        ["src-old"],
        ["src-old"],
    ]
    assert report["snapshot"]["source_ids"] == ["src-old"]
    assert report["snapshot"]["subject"] == "add node"
    assert "Private body" not in json.dumps(report)
    assert "Git-detected renames" in report["date_semantics"]


def test_cli_history_json_has_bounded_node_summary(monkeypatch, tmp_path, capsys):
    node_path = tmp_path / "knowledge_graph/core/metrics/fcr_rate.md"
    node = Node("fcr_rate", "metric", node_path, {}, "", "")
    monkeypatch.setattr(
        kg,
        "load_graph",
        lambda: type("Graph", (), {"require": lambda self, _id: node})(),
    )
    monkeypatch.setattr(
        history,
        "node_history",
        lambda _path, **kwargs: {
            "node_path": "knowledge_graph/core/metrics/fcr_rate.md",
            "as_of": kwargs["as_of"].isoformat() if kwargs["as_of"] else None,
            "snapshot": None,
            "history": [],
            "history_truncated": False,
            "limitation": "test limitation",
        },
    )

    assert cli.main(["kg", "history", "fcr_rate", "--as-of", "2026-12-31", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["as_of"] == "2026-12-31"
