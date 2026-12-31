from __future__ import annotations

from pathlib import Path

from eval.subprocess_env import isolated_python_env


def test_isolated_python_env_keeps_only_allowed_host_values(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", "/system/bin")
    monkeypatch.setenv("HOME", "/home/tester")
    monkeypatch.setenv("TMPDIR", "/tmp/tester")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_CTYPE", raising=False)
    monkeypatch.setenv("PYTHONPATH", "/untrusted/imports")
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")
    monkeypatch.setenv("TRACEBENCH_ROOT", "/untrusted/checkout")
    import_root = tmp_path / "trusted-source"
    import_root.mkdir()

    env = isolated_python_env(import_root)

    assert env == {
        "PATH": "/system/bin",
        "HOME": "/home/tester",
        "TMPDIR": "/tmp/tester",
        "LANG": "en_US.UTF-8",
        "PYTHONPATH": str(import_root.resolve()),
    }
