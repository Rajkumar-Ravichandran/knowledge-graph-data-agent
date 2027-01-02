"""`spa doctor`: check the local setup and say how to fix each problem.

Checks: Python version, core dependencies, optional extras, the demo warehouse, the active
warehouse backend's settings, knowledge graph validity and index freshness, git hooks, the
private scan denylist, and the optional MCP / Neo4j / archive / Google adapters.

Each check is `ok`, `warn` (works, but something is missing or degraded) or `fail` (the core
workflow will not work). Exit code 1 if any check fails.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from spa.paths import KG_ROOT, REPO_ROOT, demo_db

MIN_PYTHON = (3, 11)
_LIGHTGBM_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(.*)$")
_LIGHTGBM_ADVISORY = "https://github.com/advisories/GHSA-fhjh-xqqj-cjf5"
CORE_MODULES = ("duckdb", "pandas", "numpy", "yaml", "sqlglot")
PIP_NAMES = {
    "googleapiclient": "google-api-python-client",
    "google_auth_oauthlib": "google-auth-oauthlib",
    "sklearn": "scikit-learn",
    "sentence_transformers": "sentence-transformers",
    "psycopg": "psycopg[binary]",
}
# Keyed by the extra's name in pyproject.toml, so the fix is `pip install -e '.[<name>]'`.
OPTIONAL_GROUPS: dict[str, tuple[tuple[str, ...], str]] = {
    "stats": (("scipy", "statsmodels", "sklearn"), "significance tests, forecasting, causal"),
    "causal-ml": (("econml",), "double machine learning estimators"),
    "voc": (("sentence_transformers",), "embedding search over transcripts"),
    "mcp": (("mcp",), "KG MCP server"),
    "graph": (("networkx", "neo4j"), "graph export and the optional Neo4j backend"),
    "integrations": (("boto3", "requests"), "S3 archive and GitHub crawling"),
    "postgres": (("psycopg",), "the optional PostgreSQL warehouse adapter"),
    "google": (("googleapiclient", "google_auth_oauthlib"), "Google Workspace delivery"),
}


@dataclass
class Check:
    name: str
    status: str  # ok | warn | fail
    detail: str
    fix: str = ""


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def check_python() -> Check:
    v = sys.version_info
    found = f"{v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) < MIN_PYTHON:
        return Check(
            "python", "fail", f"Python {found}", f"use Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+"
        )
    return Check("python", "ok", f"Python {found} at {sys.executable}")


def check_core_deps() -> Check:
    missing = [m for m in CORE_MODULES if not _has(m)]
    if missing:
        return Check(
            "core deps", "fail", f"missing: {', '.join(missing)}", "pip install -e '.[dev]'"
        )
    return Check("core deps", "ok", ", ".join(CORE_MODULES))


def check_optional() -> list[Check]:
    out = []
    for group, (modules, purpose) in OPTIONAL_GROUPS.items():
        missing = [m for m in modules if not _has(m)]
        if missing:
            out.append(
                Check(
                    f"extra: {group}",
                    "warn",
                    f"not installed ({purpose})",
                    f"pip install -e '.[{group}]'  (needs "
                    f"{', '.join(PIP_NAMES.get(m, m) for m in missing)})",
                )
            )
        else:
            out.append(Check(f"extra: {group}", "ok", purpose))
    return out


def check_lightgbm_advisory() -> Check:
    """Warn when the optional causal extra exposes the known LightGBM issue."""
    try:
        version = importlib.metadata.version("lightgbm")
    except importlib.metadata.PackageNotFoundError:
        return Check("LightGBM advisory", "ok", "LightGBM is not installed")

    match = _LIGHTGBM_VERSION.fullmatch(version)
    if match is None or match.group(4):
        return Check(
            "LightGBM advisory",
            "warn",
            f"cannot confirm advisory status for LightGBM {version}",
            f"check {_LIGHTGBM_ADVISORY} and the upstream release notes",
        )

    release = tuple(int(part) for part in match.groups()[:3])
    if release <= (4, 7, 0):
        return Check(
            "LightGBM advisory",
            "warn",
            f"LightGBM {version} is in the affected range (<= 4.7.0; CVE-2026-92786)",
            "do not load untrusted LightGBM text models or request SHAP contributions; "
            f"check {_LIGHTGBM_ADVISORY} for a fixed release",
        )

    return Check(
        "LightGBM advisory",
        "warn",
        f"LightGBM {version} is outside the listed affected range; this check does not "
        "confirm that the upstream parser fix is present",
        f"verify {_LIGHTGBM_ADVISORY} and the upstream release notes",
    )


def check_demo_db(path: Path | None = None, expected: list[str] | None = None) -> Check:
    path = Path(path or demo_db())
    if not path.exists():
        return Check("demo warehouse", "warn", f"not found at {path}", "spa data generate")
    try:
        from spa.sql.duckdb_safe import connect_readonly

        con = connect_readonly(path)
        try:
            tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        finally:
            con.close()
    except Exception as e:
        return Check(
            "demo warehouse", "fail", f"cannot open {path}: {e}", "spa data generate --force"
        )
    missing = sorted(set(expected or []) - tables)
    if missing:
        return Check(
            "demo warehouse",
            "fail",
            f"missing tables: {', '.join(missing)}",
            "spa data generate --force",
        )
    return Check("demo warehouse", "ok", f"{len(tables)} tables at {path}")


def check_backend() -> Check:
    try:
        from spa.sql.backends import BigQueryBackend, PostgresBackend, SnowflakeBackend, get_backend
    except ImportError:
        return Check("warehouse backend", "warn", "backends unavailable (ImportError)")
    try:
        backend = get_backend()
    except Exception as e:
        return Check(
            "warehouse backend",
            "fail",
            f"backend initialization failed ({type(e).__name__})",
            "check config/warehouse.yaml and SPA_BACKEND",
        )
    if isinstance(backend, PostgresBackend):
        if not backend.dsn:
            return Check(
                "warehouse backend",
                "fail",
                "PostgreSQL DSN is not configured",
                "set POSTGRES_DSN and select backend: postgres",
            )
        if not _has("psycopg"):
            return Check(
                "warehouse backend",
                "warn",
                "PostgreSQL driver is not installed",
                "pip install -e '.[postgres]'",
            )
        return Check(
            "warehouse backend",
            "ok",
            "PostgreSQL is configured; doctor does not test the network connection",
        )
    if isinstance(backend, BigQueryBackend):
        if not backend.project:
            return Check(
                "warehouse backend",
                "fail",
                "BigQuery project is not configured",
                "set BIGQUERY_PROJECT and select backend: bigquery",
            )
        if not _has("google.cloud.bigquery"):
            return Check(
                "warehouse backend",
                "warn",
                "BigQuery driver is not installed",
                "pip install -e '.[bigquery]'",
            )
        return Check(
            "warehouse backend",
            "ok",
            "BigQuery is configured; doctor does not test credentials or network access",
        )
    if isinstance(backend, SnowflakeBackend):
        missing = [
            name
            for name in ("account", "user", "password", "warehouse", "database", "schema")
            if not getattr(backend, name).strip()
        ]
        if missing:
            return Check(
                "warehouse backend",
                "fail",
                f"Snowflake settings are missing: {', '.join(missing)}",
                "set the matching SNOWFLAKE_* environment variables and select backend: snowflake",
            )
        if not _has("snowflake.connector"):
            return Check(
                "warehouse backend",
                "warn",
                "Snowflake driver is not installed",
                "pip install -e '.[snowflake]'",
            )
        return Check(
            "warehouse backend",
            "ok",
            "Snowflake is configured; doctor does not test credentials or network access",
        )
    missing = backend.missing_settings() if hasattr(backend, "missing_settings") else []
    if hasattr(backend, "missing_settings"):
        detail = f"{backend.name} is a stub adapter"
        if missing:
            detail += f"; unset: {', '.join(missing)}"
        return Check(
            "warehouse backend",
            "warn",
            detail,
            "implement the adapter in src/spa/sql/backends.py, or use SPA_BACKEND=duckdb",
        )
    return Check("warehouse backend", "ok", backend.name)


def check_kg(root: Path | None = None) -> list[Check]:
    root = Path(root or KG_ROOT)
    editable_fix = "pip install -e '.[dev]' (non-editable installs do not ship knowledge_graph/)"
    if not root.is_dir():
        return [
            Check(
                "knowledge graph",
                "fail",
                f"KG root missing at {root}",
                editable_fix,
            )
        ]
    try:
        from spa.kg.validate import validate
    except ImportError as e:
        return [Check("knowledge graph", "warn", f"validator unavailable: {e}")]
    report = validate(root)
    if report.n_nodes == 0:
        return [Check("knowledge graph", "fail", "0 nodes loaded", editable_fix)]
    errors = report.errors()
    warnings = [i for i in report.issues if i.severity == "warning"]
    out = []
    if errors:
        first = str(errors[0]).replace(str(root) + os.sep, "")
        out.append(
            Check(
                "knowledge graph",
                "fail",
                f"{report.n_nodes} nodes, {len(errors)} errors (first: {first})",
                "spa kg validate",
            )
        )
    else:
        detail = f"{report.n_nodes} nodes valid" + (
            f", {len(warnings)} warnings" if warnings else ""
        )
        out.append(Check("knowledge graph", "ok", detail))
    try:
        from spa.kg.index import index_is_current

        if not index_is_current(root):
            out.append(Check("kg index", "warn", "INDEX.md is out of date", "spa kg index"))
        else:
            out.append(Check("kg index", "ok", "INDEX.md is current"))
    except ImportError:
        pass
    staged = (
        [
            p
            for p in (root / "_staged").rglob("*.md")
            if "_rejected" not in p.parts and not p.name.startswith("_")
        ]
        if (root / "_staged").exists()
        else []
    )
    if staged:
        out.append(
            Check("staged drafts", "warn", f"{len(staged)} awaiting review", "spa kg review list")
        )
    return out


def check_git_hooks(repo: Path | None = None) -> Check:
    repo = Path(repo or REPO_ROOT)
    if not (repo / ".git").exists():
        return Check("git hooks", "ok", "not a git checkout; skipped")
    try:
        configured = subprocess.run(
            ["git", "-C", str(repo), "config", "--path", "--get", "core.hooksPath"],
            capture_output=True,
            text=True,
        )
        hook_path = configured.stdout.strip()
        if not hook_path:
            hook_path = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--git-path", "hooks/pre-commit"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return Check("git hooks", "warn", "could not locate pre-commit hook")
    hook = Path(hook_path)
    if not hook.is_absolute():
        hook = repo / hook
    if hook.exists() and "git_hooks" in os.path.realpath(hook):
        return Check("git hooks", "ok", "pre-commit hook installed")
    return Check(
        "git hooks", "warn", "pre-commit hook not installed", "bash scripts/git_hooks/install.sh"
    )


def check_denylist() -> Check:
    path = Path(os.environ.get("SPA_DENYLIST") or Path.home() / ".spa" / "denylist.txt")
    if path.exists():
        return Check("scan denylist", "ok", "private denylist present (terms not shown)")
    return Check(
        "scan denylist",
        "warn",
        "no private denylist; generic scan rules only",
        f"optional: list organisation-specific terms in {path}",
    )


def check_adapters() -> list[Check]:
    out = []
    neo = [k for k in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD") if not os.environ.get(k)]
    if neo:
        out.append(Check("neo4j backend", "ok", "not configured (markdown backend is the default)"))
    elif not _has("neo4j"):
        out.append(
            Check("neo4j backend", "warn", "NEO4J_* set but driver missing", "pip install neo4j")
        )
    else:
        out.append(Check("neo4j backend", "ok", "configured; run mcp_server/doctor.sh for details"))
    backend = (os.environ.get("SPA_ARCHIVE_BACKEND") or "local").lower()
    if backend == "s3":
        if not os.environ.get("SPA_ARCHIVE_BUCKET"):
            out.append(
                Check(
                    "archive",
                    "fail",
                    "s3 backend without SPA_ARCHIVE_BUCKET",
                    "set SPA_ARCHIVE_BUCKET or SPA_ARCHIVE_BACKEND=local",
                )
            )
        elif not _has("boto3"):
            out.append(Check("archive", "fail", "s3 backend without boto3", "pip install boto3"))
        else:
            out.append(Check("archive", "ok", "s3 backend configured"))
    else:
        out.append(Check("archive", "ok", f"{backend} backend"))
    try:
        from spa.integrations.google import status

        g = status()
        if g["token"] and g["libraries"]:
            out.append(Check("google", "ok", "token cached"))
        elif g["client_secrets"]:
            out.append(
                Check(
                    "google",
                    "warn",
                    "client secrets set but no token",
                    "python -m spa.integrations.google login",
                )
            )
        else:
            out.append(Check("google", "ok", "not configured (optional)"))
    except ImportError:
        pass
    return out


def _expected_tables() -> list[str]:
    try:
        from spa.kg.loader import load_graph

        return [str(n.get("full_name", n.id)) for n in load_graph().of_type("table")]
    except Exception:
        return []


def run_checks(kg_root: Path | None = None, db: Path | None = None) -> list[Check]:
    checks: list[Check] = [check_python(), check_core_deps()]
    steps: list[Callable[[], Check | list[Check]]] = [
        check_optional,
        check_lightgbm_advisory,
        lambda: check_demo_db(db, _expected_tables()),
        check_backend,
        lambda: check_kg(kg_root),
        check_git_hooks,
        check_denylist,
        check_adapters,
    ]
    for step in steps:
        try:
            result = step()
        except Exception as e:  # a broken check must not hide the others
            result = Check(
                getattr(step, "__name__", "check"),
                "fail",
                f"check crashed ({type(e).__name__})",
            )
        checks += result if isinstance(result, list) else [result]
    return checks


def render(checks: list[Check]) -> str:
    width = max(len(c.name) for c in checks)
    lines = []
    for c in checks:
        lines.append(f"  {c.status.upper():4}  {c.name:<{width}}  {c.detail}")
        if c.fix and c.status != "ok":
            lines.append(f"  {'':4}  {'':<{width}}  fix: {c.fix}")
    fails = sum(c.status == "fail" for c in checks)
    warns = sum(c.status == "warn" for c in checks)
    lines.append(f"\n{fails} failing, {warns} warnings, {len(checks) - fails - warns} ok")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spa doctor", description="Check the local setup.")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--kg-root", type=Path, default=None)
    ap.add_argument("--db", type=Path, default=None, help="demo DuckDB path")
    args = ap.parse_args(argv)
    checks = run_checks(args.kg_root, args.db)
    if args.json:
        print(json.dumps([asdict(c) for c in checks], indent=1))
    else:
        print("spa doctor\n")
        print(render(checks))
    return 1 if any(c.status == "fail" for c in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
