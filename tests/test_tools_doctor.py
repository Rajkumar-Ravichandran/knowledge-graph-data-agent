"""spa.doctor: each check's ok/warn/fail logic and the CLI."""

from __future__ import annotations

import json
import subprocess

import duckdb
import pytest
from test_tools_kgfixture import make_kg

from spa import doctor


def test_python_and_core_deps_ok():
    assert doctor.check_python().status == "ok"
    assert doctor.check_core_deps().status == "ok"


def test_missing_core_dep_fails(monkeypatch):
    monkeypatch.setattr(doctor, "_has", lambda m: m != "sqlglot")
    check = doctor.check_core_deps()
    assert check.status == "fail" and "sqlglot" in check.detail


def test_optional_extras_warn_with_pip_names(monkeypatch):
    monkeypatch.setattr(doctor, "_has", lambda m: False)
    checks = {c.name: c for c in doctor.check_optional()}
    assert all(c.status == "warn" for c in checks.values())
    assert "google-api-python-client" in checks["extra: google"].fix


def test_lightgbm_advisory_is_clear_when_not_installed(monkeypatch):
    def missing(_name):
        raise doctor.importlib.metadata.PackageNotFoundError("lightgbm")

    monkeypatch.setattr(doctor.importlib.metadata, "version", missing)
    check = doctor.check_lightgbm_advisory()
    assert check.status == "ok"
    assert check.detail == "LightGBM is not installed"


@pytest.mark.parametrize("version", ["4.6.0", "4.7.0"])
def test_lightgbm_advisory_warns_for_affected_versions(monkeypatch, version):
    monkeypatch.setattr(doctor.importlib.metadata, "version", lambda _name: version)
    check = doctor.check_lightgbm_advisory()
    assert check.status == "warn"
    assert "CVE-2026-92786" in check.detail
    assert "untrusted LightGBM text models" in check.fix


@pytest.mark.parametrize("version", ["4.8.0rc1", "unknown"])
def test_lightgbm_advisory_does_not_guess_on_unreleased_or_unknown_versions(monkeypatch, version):
    monkeypatch.setattr(doctor.importlib.metadata, "version", lambda _name: version)
    check = doctor.check_lightgbm_advisory()
    assert check.status == "warn"
    assert "cannot confirm advisory status" in check.detail


def test_lightgbm_advisory_does_not_call_newer_versions_fixed(monkeypatch):
    monkeypatch.setattr(doctor.importlib.metadata, "version", lambda _name: "4.8.0")
    check = doctor.check_lightgbm_advisory()
    assert check.status == "warn"
    assert "does not confirm" in check.detail


def test_optional_extras_match_pyproject(monkeypatch):
    import tomllib

    from spa.paths import REPO_ROOT

    extras = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"][
        "optional-dependencies"
    ]
    assert set(doctor.OPTIONAL_GROUPS) <= set(extras) - {"dev"}
    monkeypatch.setattr(doctor, "_has", lambda m: False)
    for check in doctor.check_optional():
        group = check.name.removeprefix("extra: ")
        assert check.fix.startswith(f"pip install -e '.[{group}]'"), check.fix


def test_demo_db_states(tmp_path):
    assert doctor.check_demo_db(tmp_path / "none.duckdb").status == "warn"
    path = tmp_path / "w.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE tickets (a INT)")
    con.close()
    assert doctor.check_demo_db(path, ["tickets"]).status == "ok"
    missing = doctor.check_demo_db(path, ["tickets", "teams"])
    assert missing.status == "fail" and "teams" in missing.detail
    (tmp_path / "junk.duckdb").write_text("not a database")
    assert doctor.check_demo_db(tmp_path / "junk.duckdb").status == "fail"


def test_missing_kg_root_fails(tmp_path):
    checks = doctor.check_kg(tmp_path / "nope")
    assert checks[0].status == "fail" and "missing" in checks[0].detail.lower()


def test_zero_node_kg_fails(tmp_path):
    kg = tmp_path / "kg"
    kg.mkdir()
    (kg / "INDEX.md").write_text("# index\n")
    checks = doctor.check_kg(kg)
    assert checks[0].status == "fail" and "0 nodes" in checks[0].detail


def test_kg_checks(tmp_path):
    kg = make_kg(tmp_path / "kg")
    checks = {c.name: c for c in doctor.check_kg(kg)}
    assert checks["knowledge graph"].status == "ok"
    assert checks["kg index"].status == "warn"  # no INDEX.md in the fixture
    (kg / "_staged" / "tables").mkdir()
    (kg / "_staged" / "tables" / "x.md").write_text("---\nid: x\n---\n")
    (kg / "core" / "segments" / "emea.md").write_text("---\nid: emea\n---\n")
    checks = {c.name: c for c in doctor.check_kg(kg)}
    assert checks["knowledge graph"].status == "fail"
    assert checks["staged drafts"].detail.startswith("1 awaiting")


def test_git_hooks_check(monkeypatch, tmp_path):
    assert doctor.check_git_hooks(tmp_path).detail.startswith("not a git checkout")
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    hook = tmp_path / ".git" / "hooks" / "pre-commit"
    monkeypatch.setattr(
        doctor.subprocess,
        "run",
        lambda args, **kwargs: subprocess.CompletedProcess(args, 0, str(hook), ""),
    )
    assert doctor.check_git_hooks(tmp_path).status == "warn"
    target = tmp_path / "scripts" / "git_hooks" / "pre-commit"
    target.parent.mkdir(parents=True)
    target.write_text("#!/bin/sh\n")
    hook.symlink_to(target)
    assert doctor.check_git_hooks(tmp_path).status == "ok"


def test_git_hooks_check_on_real_linked_worktree_with_configured_hooks_path(tmp_path):
    repo = tmp_path / "repo"
    worktree = tmp_path / "linked-worktree"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)

    scripts = repo / "scripts" / "git_hooks"
    scripts.mkdir(parents=True)
    target = scripts / "pre-commit"
    target.write_text("#!/bin/sh\nexit 0\n")
    target.chmod(0o755)
    subprocess.run(
        ["git", "-C", str(repo), "config", "core.hooksPath", "scripts/git_hooks"], check=True
    )
    (repo / "README.md").write_text("temporary doctor hook test\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Doctor test",
            "-c",
            "user.email=doctor-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-m",
            "temporary test commit",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", "-b", "doctor-linked", str(worktree)],
        check=True,
    )

    check = doctor.check_git_hooks(worktree)

    assert check.status == "ok"
    assert check.detail == "pre-commit hook installed"


def test_adapter_checks(monkeypatch):
    for k in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD", "SPA_ARCHIVE_BUCKET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SPA_ARCHIVE_BACKEND", "s3")
    checks = {c.name: c for c in doctor.check_adapters()}
    assert checks["neo4j backend"].status == "ok"
    assert checks["archive"].status == "fail" and "SPA_ARCHIVE_BUCKET" in checks["archive"].detail
    monkeypatch.setenv("SPA_ARCHIVE_BACKEND", "local")
    assert {c.name: c for c in doctor.check_adapters()}["archive"].status == "ok"


def test_backend_initialization_error_hides_exception_details(monkeypatch):
    from spa.sql import backends

    def fail_to_initialize():
        raise RuntimeError("connection password=synthetic-private-value")

    monkeypatch.setattr(backends, "get_backend", fail_to_initialize)
    check = doctor.check_backend()
    assert check.detail == "backend initialization failed (RuntimeError)"
    assert "synthetic-private-value" not in check.detail


def test_postgres_backend_doctor_reports_missing_dsn_and_optional_driver(monkeypatch, tmp_path):
    config = tmp_path / "warehouse.yaml"
    config.write_text("backend: postgres\npostgres:\n  dsn: ${POSTGRES_DSN}\n")
    monkeypatch.setenv("SPA_WAREHOUSE_CONFIG", str(config))
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    monkeypatch.delenv("POSTGRES_DSN", raising=False)

    missing_dsn = doctor.check_backend()
    assert missing_dsn.status == "fail"
    assert missing_dsn.fix == "set POSTGRES_DSN and select backend: postgres"

    monkeypatch.setenv("POSTGRES_DSN", "postgresql://synthetic")
    monkeypatch.setattr(doctor, "_has", lambda module: module != "psycopg")
    missing_driver = doctor.check_backend()
    assert missing_driver.status == "warn"
    assert missing_driver.fix == "pip install -e '.[postgres]'"

    monkeypatch.setattr(doctor, "_has", lambda _module: True)
    configured = doctor.check_backend()
    assert configured.status == "ok"
    assert "does not test the network" in configured.detail


def test_bigquery_backend_doctor_reports_project_and_optional_driver(monkeypatch, tmp_path):
    config = tmp_path / "warehouse.yaml"
    config.write_text("backend: bigquery\nbigquery:\n  project: ${BIGQUERY_PROJECT}\n")
    monkeypatch.setenv("SPA_WAREHOUSE_CONFIG", str(config))
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    monkeypatch.delenv("BIGQUERY_PROJECT", raising=False)

    missing_project = doctor.check_backend()
    assert missing_project.status == "fail"
    assert missing_project.fix == "set BIGQUERY_PROJECT and select backend: bigquery"

    monkeypatch.setenv("BIGQUERY_PROJECT", "synthetic-project")
    monkeypatch.setattr(doctor, "_has", lambda module: module != "google.cloud.bigquery")
    missing_driver = doctor.check_backend()
    assert missing_driver.status == "warn"
    assert missing_driver.fix == "pip install -e '.[bigquery]'"

    monkeypatch.setattr(doctor, "_has", lambda _module: True)
    configured = doctor.check_backend()
    assert configured.status == "ok"
    assert "does not test credentials or network access" in configured.detail


def test_snowflake_backend_doctor_reports_missing_settings_and_driver(monkeypatch, tmp_path):
    config = tmp_path / "warehouse.yaml"
    config.write_text(
        "backend: snowflake\nsnowflake:\n"
        "  account: ${SNOWFLAKE_ACCOUNT}\n  user: ${SNOWFLAKE_USER}\n"
        "  password: ${SNOWFLAKE_PASSWORD}\n  warehouse: ${SNOWFLAKE_WAREHOUSE}\n"
        "  database: ${SNOWFLAKE_DATABASE}\n  schema: ${SNOWFLAKE_SCHEMA}\n"
    )
    monkeypatch.setenv("SPA_WAREHOUSE_CONFIG", str(config))
    monkeypatch.delenv("SPA_BACKEND", raising=False)
    for var in (
        "SNOWFLAKE_ACCOUNT",
        "SNOWFLAKE_USER",
        "SNOWFLAKE_PASSWORD",
        "SNOWFLAKE_WAREHOUSE",
        "SNOWFLAKE_DATABASE",
        "SNOWFLAKE_SCHEMA",
    ):
        monkeypatch.delenv(var, raising=False)

    missing_settings = doctor.check_backend()
    assert missing_settings.status == "fail"
    assert "account" in missing_settings.detail
    assert "password" in missing_settings.detail

    for var in (
        "SNOWFLAKE_ACCOUNT",
        "SNOWFLAKE_USER",
        "SNOWFLAKE_PASSWORD",
        "SNOWFLAKE_WAREHOUSE",
        "SNOWFLAKE_DATABASE",
        "SNOWFLAKE_SCHEMA",
    ):
        monkeypatch.setenv(var, "synthetic")
    monkeypatch.setattr(doctor, "_has", lambda module: module != "snowflake.connector")
    missing_driver = doctor.check_backend()
    assert missing_driver.status == "warn"
    assert missing_driver.fix == "pip install -e '.[snowflake]'"

    monkeypatch.setattr(doctor, "_has", lambda _module: True)
    configured = doctor.check_backend()
    assert configured.status == "ok"
    assert "does not test credentials or network access" in configured.detail


def test_denylist_terms_never_printed(monkeypatch, tmp_path):
    secret = tmp_path / "deny.txt"
    secret.write_text("supersecretterm\n")
    monkeypatch.setenv("SPA_DENYLIST", str(secret))
    check = doctor.check_denylist()
    assert check.status == "ok" and "supersecretterm" not in check.detail


def test_crashing_check_is_reported_not_raised(monkeypatch):
    def boom():
        raise RuntimeError("password=synthetic-private-value")

    monkeypatch.setattr(doctor, "check_backend", boom)
    checks = doctor.run_checks()
    failed = next(c for c in checks if c.status == "fail")
    assert failed.detail == "check crashed (RuntimeError)"
    assert "synthetic-private-value" not in failed.detail


@pytest.mark.parametrize("as_json", [True, False])
def test_cli_exit_code_follows_failures(monkeypatch, capsys, tmp_path, as_json):
    kg = make_kg(tmp_path / "kg")
    monkeypatch.setattr(
        doctor, "check_backend", lambda: doctor.Check("warehouse backend", "ok", "x")
    )
    args = ["--kg-root", str(kg), "--db", str(tmp_path / "none.duckdb")] + (
        ["--json"] if as_json else []
    )
    code = doctor.main(args)
    out = capsys.readouterr().out
    if as_json:
        statuses = [c["status"] for c in json.loads(out)]
        assert code == (1 if "fail" in statuses else 0)
    else:
        assert "spa doctor" in out and "failing" in out
