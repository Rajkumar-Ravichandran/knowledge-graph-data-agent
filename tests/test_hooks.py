"""Tests for the agent-layer hooks: the mutating-SQL guard and the session-start script."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HOOKS = REPO / "hooks"
GUARD_PATH = HOOKS / "guard_mutating_sql.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("guard_mutating_sql", GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load_guard()


def run_guard(payload: object) -> subprocess.CompletedProcess[str]:
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(GUARD_PATH)],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def bash(command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


BLOCKED = [
    'spa sql "DROP TABLE contacts"',
    "spa sql 'DELETE FROM contacts WHERE is_test = TRUE'",
    'spa sql "SELECT 1; DROP TABLE contacts"',
    'spa sql "insert into contacts values (1)"',
    "spa sql \"UPDATE contacts SET channel = 'chat'\"",
    'spa sql "CREATE TABLE t AS SELECT * FROM contacts"',
    'spa sql "ALTER TABLE contacts ADD COLUMN x INT"',
    'spa sql "TRUNCATE contacts"',
    'spa sql "MERGE INTO contacts USING s ON 1=1 WHEN MATCHED THEN DELETE"',
    "spa sql \"COPY contacts TO 'out.csv'\"",
    'spa sql "GRANT SELECT ON contacts TO public"',
    'spa sql "REVOKE SELECT ON contacts FROM public"',
    '.venv/bin/python -m spa.cli sql "drop view v"',
    '/usr/local/bin/spa sql --sql "DELETE FROM agents"',
    'spa sql --sql="DELETE FROM agents"',
    'spa sql "SELECT 1 -- harmless\n; DELETE FROM agents"',
    'duckdb acme.duckdb "DROP TABLE contacts"',
    'echo "SELECT 1; DELETE FROM contacts" | spa sql --stdin',
    "python -c \"from spa.sql_executor import run_sql; run_sql('DELETE FROM contacts')\"",
    "spa sql --stdin <<'EOF'\nSELECT 1;\nDROP TABLE contacts;\nEOF",
    'cd /tmp && spa sql "WITH x AS (SELECT 1) DELETE FROM contacts"',
]

ALLOWED = [
    'spa sql "SELECT COUNT(*) FROM contacts c WHERE c.is_test = FALSE"',
    "spa sql \"SELECT * FROM contacts c WHERE c.topic = 'delete account' AND c.is_test = FALSE\"",
    'spa sql "SELECT c.channel AS update, COUNT(*) AS drop FROM contacts c GROUP BY 1"',
    'spa sql "SELECT 1 -- DROP TABLE contacts"',
    'spa sql "SELECT 1 /* DELETE FROM contacts */"',
    'spa sql "SELECT \\"update\\" FROM t"',
    'spa sql "SELECT t.update, t.created_at, last_update FROM t"',
    'spa sql "SELECT 1" --out drop.csv',
    "spa sql --stdin <<'EOF'\nSELECT * FROM contacts c\nWHERE c.topic = 'delete'\n  AND c.is_test = FALSE\nEOF",
    "spa metric fcr_rate --start 2025-08-01 --end 2025-08-31 --by vendor",
    "spa rca fcr_rate --baseline 2025-07-07:2025-07-20 --current 2025-08-04:2025-08-17",
    'git commit -m "update docs and drop stale notes"',
    "ls -la && grep -rn 'insert' knowledge_graph/",
    "rm -rf build/",
    'spa kg review --reject foo --reason "drop this"',
    "echo \"it's",
]


DUCKDB_FILE_AND_EXTENSION_COMMANDS = [
    "spa sql \"COPY (SELECT * FROM contacts) TO '/tmp/x.csv'\"",
    "duckdb acme.duckdb \"COPY (SELECT * FROM contacts) TO '/tmp/x.csv'\"",
    'spa sql "INSTALL httpfs"',
    'duckdb acme.duckdb "INSTALL httpfs"',
    'duckdb acme.duckdb "FORCE INSTALL httpfs"',
    'duckdb acme.duckdb "LOAD httpfs"',
    "duckdb acme.duckdb \"ATTACH 'other.db' AS o\"",
    "duckdb acme.duckdb \"ATTACH DATABASE 'other.db'\"",
    "duckdb acme.duckdb \"EXPORT DATABASE '/tmp/dump'\"",
    "duckdb acme.duckdb \"IMPORT DATABASE '/tmp/dump'\"",
    'spa sql "WITH gone AS (DELETE FROM contacts RETURNING *) SELECT * FROM gone"',
    'spa sql "WITH x AS (INSERT INTO t VALUES (1) RETURNING *) SELECT 1"',
    'spa sql "SELECT 1; PRAGMA enable_external_access"',
]
BLOCKED += DUCKDB_FILE_AND_EXTENSION_COMMANDS
ALLOWED += [
    "pip install duckdb",
    'bash -c "pip install duckdb sqlglot"',
    'git commit -m "load fixtures before export"',
]


@pytest.mark.parametrize("command", BLOCKED)
def test_blocks_mutating_sql(command: str) -> None:
    assert guard.check_command(command) is not None, command
    result = run_guard(bash(command))
    assert result.returncode == 2
    assert "read-only" in result.stderr


@pytest.mark.parametrize("command", ALLOWED)
def test_allows_read_only_and_unrelated_commands(command: str) -> None:
    assert guard.check_command(command) is None, command
    result = run_guard(bash(command))
    assert result.returncode == 0, result.stderr


def test_reads_sql_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.sql"
    bad.write_text("SELECT 1;\n-- comment\nDELETE FROM contacts;\n")
    good = tmp_path / "good.sql"
    good.write_text("SELECT 'drop' AS label FROM contacts c WHERE c.is_test = FALSE\n")
    assert guard.check_command(f"spa sql --file {bad}") is not None
    assert guard.check_command(f"spa sql -f {good}") is None


def test_ignores_other_tools_and_bad_input() -> None:
    assert (
        run_guard({"tool_name": "Write", "tool_input": {"content": "DROP TABLE x"}}).returncode == 0
    )
    assert run_guard("not json").returncode == 0
    assert run_guard({"tool_name": "Bash", "tool_input": {}}).returncode == 0
    assert run_guard([]).returncode == 0


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT 'DROP TABLE x'", None),
        ("SELECT a AS delete FROM t", None),
        ("select x from t; update t set x = 1", "UPDATE"),
        ("SELECT $$DROP$$", None),
        ("SELECT 'it''s' ; DROP TABLE t", "DROP"),
    ],
)
def test_find_mutating_keyword(sql: str, expected: str | None) -> None:
    assert guard.find_mutating_keyword(sql) == expected


def session_context(stdout: str) -> str:
    """The context a SessionStart hook adds: hookSpecificOutput.additionalContext."""
    payload = json.loads(stdout)
    output = payload["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    return output["additionalContext"]


def run_session_start(tmp_path: Path, script: Path | None = None, **extra: str):
    env = {
        k: v for k, v in os.environ.items() if k not in ("CLAUDE_ENV_FILE", "CLAUDE_PLUGIN_ROOT")
    }
    env["SPA_HOME"] = str(tmp_path / "home")
    env.update(extra)
    return subprocess.run(
        ["bash", str(script or HOOKS / "session_start.sh")],
        input="",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_session_start_creates_scratch(tmp_path: Path) -> None:
    env_file = tmp_path / "env.sh"
    env = {**os.environ, "SPA_HOME": str(tmp_path / "home"), "CLAUDE_ENV_FILE": str(env_file)}
    result = subprocess.run(
        ["bash", str(HOOKS / "session_start.sh")],
        input=json.dumps({"session_id": "abc-123/../x"}),
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    scratch = tmp_path / "home" / "scratch" / "abc-123x"
    assert scratch.is_dir()
    assert (scratch / "sections").is_dir()
    assert (tmp_path / "home" / "output").is_dir()
    assert str(scratch) in session_context(result.stdout)
    assert "SPA_SCRATCH" in env_file.read_text()


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_session_start_without_input(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_ENV_FILE"}
    env["SPA_HOME"] = str(tmp_path)
    result = subprocess.run(
        ["bash", str(HOOKS / "session_start.sh")],
        input="",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    created = list((tmp_path / "scratch").iterdir())
    assert len(created) == 1 and created[0].name.startswith("session-")
    assert "Session scratch directory" in session_context(result.stdout)


def test_hooks_json_is_valid() -> None:
    config = json.loads((HOOKS / "hooks.json").read_text())
    pre = config["hooks"]["PreToolUse"][0]
    assert pre["matcher"] == "Bash"
    assert "guard_mutating_sql.py" in pre["hooks"][0]["command"]
    assert "session_start.sh" in config["hooks"]["SessionStart"][0]["hooks"][0]["command"]


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.skipif(
    not (HOOKS / "routing-core.md").is_file(), reason="routing core not generated yet"
)
def test_session_start_injects_routing_core_from_source_repo(tmp_path: Path) -> None:
    context = session_context(run_session_start(tmp_path).stdout)
    core = (HOOKS / "routing-core.md").read_text("utf-8").strip()
    assert context.index("Session scratch directory") < context.index(core[:60])
    assert core in context


def _fake_plugin(root: Path, core_text: str | None) -> Path:
    hooks = root / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy(HOOKS / "session_start.sh", hooks / "session_start.sh")
    if core_text is not None:
        (hooks / "routing-core.md").write_text(core_text)
    return hooks / "session_start.sh"


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_session_start_prefers_plugin_root(tmp_path: Path) -> None:
    plugin = tmp_path / "plugin"
    _fake_plugin(plugin, "# Plugin routing core\nplugin rule\n")
    elsewhere = _fake_plugin(tmp_path / "other", "# Other core\n")
    result = run_session_start(tmp_path, elsewhere, CLAUDE_PLUGIN_ROOT=str(plugin))
    context = session_context(result.stdout)
    assert "plugin rule" in context
    assert "Other core" not in context


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_session_start_falls_back_to_script_dir(tmp_path: Path) -> None:
    script = _fake_plugin(tmp_path / "copy", "# Local core\nlocal rule\n")
    result = run_session_start(tmp_path, script, CLAUDE_PLUGIN_ROOT=str(tmp_path / "missing"))
    assert "local rule" in session_context(result.stdout)


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_session_start_without_routing_core(tmp_path: Path) -> None:
    script = _fake_plugin(tmp_path / "bare", None)
    context = session_context(run_session_start(tmp_path, script).stdout)
    assert "Session scratch directory" in context
    assert "read AGENTS.md" in context


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_session_start_plain_text_without_python(tmp_path: Path) -> None:
    script = _fake_plugin(tmp_path / "nopy", "# Core\nplain rule\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("cat", "mkdir", "date", "tr", "cut", "dirname"):
        found = shutil.which(tool)
        if found is None:
            pytest.skip(f"{tool} not available")
        (bin_dir / tool).symlink_to(found)
    result = subprocess.run(
        [shutil.which("bash"), str(script)],
        input="",
        capture_output=True,
        text=True,
        env={"PATH": str(bin_dir), "HOME": str(tmp_path), "SPA_HOME": str(tmp_path / "home")},
        check=True,
    )
    assert result.stdout.startswith("Service Performance Data Agent session started.")
    assert "plain rule" in result.stdout
