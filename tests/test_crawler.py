"""Crawler: classification, extraction, fetching (local + mocked GitHub), manifest, drafts, CLI."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest
import yaml
from test_tools_kgfixture import load_script, make_kg

from spa.crawler import Manifest, run_crawl
from spa.crawler.classify import Category, classify
from spa.crawler.extract import (
    extract,
    extract_config,
    extract_doc,
    extract_sql,
    sql_strings_in_code,
)
from spa.crawler.fetcher import FetchError, GitHubClient, fetch, parse_github, source_key, wanted
from spa.kg.loader import parse_markdown

DAY = dt.date(2026, 1, 10)
PIPELINE_SQL = """
-- daily rollup
WITH recent AS (SELECT * FROM ops.orders o WHERE o.order_date >= '2025-01-01')
INSERT INTO mart.daily_orders
SELECT r.region, COUNT(*) AS n_orders, SUM(r.amount) AS revenue
FROM recent r JOIN ops.customers cu ON r.customer_id = cu.customer_id
WHERE cu.is_test = FALSE AND r.status <> 'void'
GROUP BY r.region;
"""


# ---------------------------------------------------------------- classify


@pytest.mark.parametrize(
    ("path", "content", "expected"),
    [
        ("etl/a.sql", "", Category.SQL),
        ("etl/job.py", 'Q = """SELECT a FROM t"""', Category.PYTHON_SQL),
        ("etl/util.py", "def f(): return 1", Category.SKIP),
        ("conf/job.yaml", "", Category.CONFIG),
        ("README.md", "", Category.DOC),
        ("poetry.lock", "", Category.SKIP),
        (".env", "", Category.SKIP),
        ("img/logo.png", "", Category.SKIP),
    ],
)
def test_classify(path, content, expected):
    assert classify(path, content) == expected


# ---------------------------------------------------------------- extract


def test_extract_sql_lineage_columns_filters():
    f = extract_sql(PIPELINE_SQL)
    assert f.target_tables == ["mart.daily_orders"]
    assert set(f.source_tables) == {"ops.orders", "ops.customers"}
    assert "recent" in f.ctes and "recent" not in f.source_tables
    assert "order_date" in f.columns["ops.orders"]
    assert {"customer_id", "is_test"} <= set(f.columns["ops.customers"])
    assert ("n_orders", "COUNT(*)") in f.aggregates
    assert any("is_test = FALSE" in c for c in f.filters)
    assert any(t == "ops.customers" and "customer_id" in cond for t, cond in f.joins)
    assert f.parse_errors == 0


def test_extract_sql_single_table_attributes_bare_columns():
    f = extract_sql(
        "SELECT channel, COUNT(*) AS n FROM tickets WHERE is_test = FALSE GROUP BY channel"
    )
    assert f.source_tables == ["tickets"]
    assert set(f.columns["tickets"]) == {"channel", "is_test"}


def test_extract_sql_regex_fallback_on_garbage():
    f = extract_sql("SELECT FROM WHERE ((( FROM raw.events JOIN raw.users")
    assert f.parse_errors >= 1
    assert {"raw.events", "raw.users"} <= set(f.source_tables)


def test_extract_sql_multiple_statements_and_comments():
    f = extract_sql("-- only a comment;\nSELECT a FROM x.one; SELECT b FROM x.two;")
    assert f.source_tables == ["x.one", "x.two"]
    assert len(f.statements) == 2


def test_sql_strings_in_code_replaces_fstring_fields():
    code = (
        'q = f"""SELECT o.id FROM ops.orders o WHERE o.status = \'{status}\'"""\nx = """not sql"""'
    )
    (sql,) = sql_strings_in_code(code)
    assert "{status}" not in sql
    assert extract_sql(sql).source_tables == ["ops.orders"]


def test_extract_config_rules_and_table_refs():
    text = "source: ops.orders\nfile: data.csv\nhost: api.example.com\nmin_volume: 30\nfilters:\n  exclude_test: true\n"
    f = extract_config(text, "job.yml")
    assert f.format == "yaml"
    assert f.table_refs == ["ops.orders"]
    assert {"key": "min_volume", "value": 30} in f.rules
    assert {"key": "filters.exclude_test", "value": True} in f.rules
    assert extract_config('{"target": 0.8}', "x.json").rules == [{"key": "target", "value": 0.8}]
    assert extract_config("[s]\nlimit = 5\n", "x.toml").rules == [{"key": "s.limit", "value": 5}]
    assert extract_config("[s]\ncutoff = 7\n", "x.ini").rules == [{"key": "s.cutoff", "value": "7"}]
    assert extract_config("a: [unclosed", "bad.yaml").error


def test_extract_config_error_does_not_echo_source_values():
    secret = "synthetic-private-value"
    facts = extract_config(f'password: "{secret}\n', "bad.yaml")
    assert facts.error.endswith(": invalid yaml syntax")
    assert secret not in facts.error


def test_extract_doc_headings_refs_and_sql_blocks():
    text = "# Orders\n\nBuilds `mart.daily_orders` from `ops.orders`.\n\n## SQL\n\n```sql\nSELECT 1 AS x FROM ops.orders\n```\n"
    facts, blocks = extract_doc(text)
    assert facts.title == "Orders"
    assert facts.headings == [(1, "Orders"), (2, "SQL")]
    assert facts.table_refs == ["mart.daily_orders", "ops.orders"]
    assert facts.summary.startswith("Builds")
    assert blocks == ["SELECT 1 AS x FROM ops.orders"]
    assert extract("d.md", text, Category.DOC).sql.source_tables == ["ops.orders"]


# ---------------------------------------------------------------- fetch


def test_parse_github_and_source_key(tmp_path):
    assert parse_github("acme/pipelines") == ("acme", "pipelines")
    assert parse_github("https://github.com/acme/pipelines.git") == ("acme", "pipelines")
    assert parse_github(str(tmp_path)) is None
    assert source_key("acme/pipelines") == "github:acme/pipelines"


def test_wanted_filters_dirs_subpath_and_types():
    assert not wanted("node_modules/x/a.sql")
    assert wanted("sql/a.sql", subpath="sql")
    assert not wanted("other/a.sql", subpath="sql")
    assert wanted("a.SQL", include=["sql"]) and not wanted("a.md", include=[".sql"])
    assert not wanted(".env", include=[".env"])
    assert not wanted("config/.env.local", include=[".env"])
    assert not wanted(".ENV", include=[".env"])
    assert not wanted("config/.Env.production", include=[".env"])
    for path in (
        ".netrc",
        "config/.NPMRC",
        ".ssh/id_ed25519",
        ".aws/credentials",
        "keys/service-account-prod.json",
        "keys/service-account.json",
        "keys/prod-service-account.json",
        "certs/client.PEM",
        "secrets/signing-key.p8",
        "secrets/identity.p12",
        ".config/gcloud/application_default_credentials.json",
        "config/token.json",
        ".azure/accessTokens.json",
        ".azure/azureProfile.json",
        ".docker/config.json",
        ".config/gh/hosts.yml",
        ".config/azure/msal_token_cache.bin",
        ".config/azure/msal_token_cache.json",
    ):
        assert not wanted(path)


@pytest.mark.parametrize(
    "relative_path",
    [
        ".git-credentials",
        ".GIT/config",
        ".TERRAFORM/plugins/provider.bin",
        "terraform.tfstate",
        "terraform.tfstate.backup",
        ".terraform.d/credentials.tfrc.json",
        ".terraform/plugins/provider.bin",
    ],
)
def test_fetch_local_skips_vcs_and_terraform_secrets_before_reading(
    tmp_path, monkeypatch, relative_path
):
    secret_file = tmp_path / relative_path
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    secret_file.write_text("sensitive fixture data")
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(path):
        if path == secret_file:
            raise AssertionError("credential or state file must not be read")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)
    result = fetch(str(tmp_path))

    assert all(file.path != relative_path for file in result.files)
    assert result.skipped_filtered == 1


def test_fetch_local_skips_env_files_before_reading(tmp_path, monkeypatch):
    root_env = tmp_path / ".env"
    nested_env = tmp_path / "config" / ".env.local"
    nested_env.parent.mkdir()
    root_env.write_text("SECRET=fixture")
    nested_env.write_text("SECRET=fixture")
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(path):
        if path in {root_env, nested_env}:
            raise AssertionError("environment files must not be read")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    result = fetch(str(tmp_path))

    assert result.files == []
    assert result.skipped_filtered == 2


def test_fetch_local_skips_credential_files_before_reading(tmp_path, monkeypatch):
    netrc = tmp_path / ".netrc"
    ssh_key = tmp_path / ".ssh" / "id_ed25519"
    private_key = tmp_path / "secrets" / "signing-key.pem"
    gcloud_token = tmp_path / ".config" / "gcloud" / "application_default_credentials.json"
    azure_tokens = tmp_path / ".azure" / "accessTokens.json"
    docker_config = tmp_path / ".docker" / "config.json"
    gh_hosts = tmp_path / ".config" / "gh" / "hosts.yml"
    ssh_key.parent.mkdir()
    private_key.parent.mkdir()
    gcloud_token.parent.mkdir(parents=True)
    azure_tokens.parent.mkdir()
    docker_config.parent.mkdir()
    gh_hosts.parent.mkdir(parents=True)
    netrc.write_text("machine example login fixture password secret")
    ssh_key.write_text("private key fixture")
    private_key.write_text("private key fixture")
    gcloud_token.write_text("credential fixture")
    azure_tokens.write_text("credential fixture")
    docker_config.write_text("credential fixture")
    gh_hosts.write_text("credential fixture")
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(path):
        if path in {
            netrc,
            ssh_key,
            private_key,
            gcloud_token,
            azure_tokens,
            docker_config,
            gh_hosts,
        }:
            raise AssertionError("credential files must not be read")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    result = fetch(str(tmp_path))

    assert result.files == []
    assert result.skipped_filtered == 7


def test_fetch_local_does_not_read_symlinked_files(tmp_path, monkeypatch):
    source = tmp_path / "project"
    source.mkdir()
    secret = tmp_path / "outside" / "id_ed25519"
    secret.parent.mkdir()
    secret.write_text("private key fixture")
    linked_file = source / "docs" / "overview.md"
    linked_file.parent.mkdir()
    linked_file.symlink_to(secret)
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(path):
        if path in {secret, linked_file}:
            raise AssertionError("symlink targets must not be read")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    result = fetch(str(source))

    assert result.files == []


def test_fetch_local_resolves_explicit_symlink_root(tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "overview.md").write_text("selected source root")
    alias = tmp_path / "project-link"
    alias.symlink_to(source, target_is_directory=True)

    result = fetch(str(alias))

    assert result.source == str(source.resolve())
    assert [(item.path, item.content) for item in result.files] == [
        ("overview.md", "selected source root")
    ]


def test_fetch_local_fails_closed_without_secure_platform_support(tmp_path, monkeypatch):
    import spa.crawler.fetcher as fetcher

    monkeypatch.setattr(fetcher, "HAS_SECURE_LOCAL_TRAVERSAL", False)

    with pytest.raises(FetchError, match="secure local crawling requires"):
        fetch(str(tmp_path))


def test_fetch_local_rejects_symlink_replacement_before_open(tmp_path, monkeypatch):
    import os

    source = tmp_path / "project"
    source.mkdir()
    target = source / "overview.md"
    target.write_text("safe documentation")
    secret = tmp_path / "private-key"
    secret.write_text("private key fixture")
    original_open = os.open

    def replace_with_symlink(path, flags, *args, **kwargs):
        if Path(path).name == target.name:
            target.unlink()
            target.symlink_to(secret)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_with_symlink)

    result = fetch(str(source))

    assert result.files == []
    assert result.skipped_filtered == 1


def test_fetch_local_rejects_parent_symlink_replacement_before_open(tmp_path, monkeypatch):
    import os

    source = tmp_path / "project"
    source.mkdir()
    docs = source / "docs"
    docs.mkdir()
    (docs / "safe.md").write_text("safe documentation")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.md").write_text("synthetic private credential fixture")
    original_open = os.open
    replaced = False

    def replace_parent_with_symlink(path, flags, *args, **kwargs):
        nonlocal replaced
        if path == "docs" and "dir_fd" in kwargs and not replaced:
            docs.rename(source / "docs-original")
            docs.symlink_to(outside, target_is_directory=True)
            replaced = True
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_parent_with_symlink)

    result = fetch(str(source))

    assert replaced
    assert result.files == []
    assert result.skipped_filtered == 1


def test_fetch_local_closes_directory_fd_when_identity_check_fails(tmp_path, monkeypatch):
    import os

    source = tmp_path / "project"
    source.mkdir()
    (source / "docs").mkdir()
    original_open = os.open
    original_fstat = os.fstat
    original_close = os.close
    opened_child = None
    closed = set()

    def track_open(path, flags, *args, **kwargs):
        nonlocal opened_child
        fd = original_open(path, flags, *args, **kwargs)
        if path == "docs" and "dir_fd" in kwargs:
            opened_child = fd
        return fd

    def fail_child_fstat(fd):
        if fd == opened_child:
            raise OSError("simulated directory identity check failure")
        return original_fstat(fd)

    def track_close(fd):
        closed.add(fd)
        return original_close(fd)

    monkeypatch.setattr(os, "open", track_open)
    monkeypatch.setattr(os, "fstat", fail_child_fstat)
    monkeypatch.setattr(os, "close", track_close)

    result = fetch(str(source))

    assert opened_child is not None
    assert opened_child in closed
    assert result.skipped_filtered == 1


def test_fetch_local_skips_hardlinks_to_files_outside_source(tmp_path, monkeypatch):
    import os

    source = tmp_path / "project"
    source.mkdir()
    secret = tmp_path / "credentials"
    secret.write_text("synthetic private credential fixture")
    os.link(secret, source / "README.md")
    original_open = os.open

    def reject_open(path, flags, *args, **kwargs):
        if Path(path).name == "README.md":
            raise AssertionError("multiply linked files must not be opened")
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", reject_open)

    result = fetch(str(source))

    assert result.files == []
    assert result.skipped_filtered == 1


def test_fetch_local_rejects_hardlink_replacement_before_read(tmp_path, monkeypatch):
    import os

    source = tmp_path / "project"
    source.mkdir()
    target = source / "README.md"
    target.write_text("safe documentation")
    secret = tmp_path / "credentials"
    secret.write_text("synthetic private credential fixture")
    original_open = os.open

    def replace_with_hardlink(path, flags, *args, **kwargs):
        if Path(path).name == target.name:
            target.unlink()
            os.link(secret, target)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_with_hardlink)

    def reject_read(*_args, **_kwargs):
        raise AssertionError("hard-linked file bytes must not be read")

    monkeypatch.setattr(os, "fdopen", reject_read)

    result = fetch(str(source))

    assert result.files == []
    assert result.skipped_filtered == 1


def test_fetch_local_does_not_block_on_fifo_replacement(tmp_path, monkeypatch):
    import os

    source = tmp_path / "project"
    source.mkdir()
    target = source / "overview.md"
    target.write_text("safe documentation")
    original_open = os.open

    def replace_with_fifo(path, flags, *args, **kwargs):
        if Path(path).name == target.name:
            target.unlink()
            os.mkfifo(target)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_with_fifo)

    result = fetch(str(source))

    assert result.files == []
    assert result.skipped_filtered == 1


def test_fetch_local_skips_binary_and_unchanged(tmp_path):
    (tmp_path / "a.sql").write_text("SELECT 1 FROM t")
    (tmp_path / "b.bin").write_bytes(b"\x00\x01binary")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("x")
    first = fetch(str(tmp_path))
    paths = {f.path: f for f in first.files}
    assert set(paths) == {"a.sql"}
    sha = hashlib.sha256(b"SELECT 1 FROM t").hexdigest()
    assert paths["a.sql"].sha == sha
    second = fetch(str(tmp_path), known={"a.sql": sha})
    assert second.skipped_unchanged == 1 and second.files[0].content is None


def test_fetch_local_handles_deep_tree_without_python_recursion(tmp_path):
    import sys

    root = tmp_path / "deep-source"
    root.mkdir()
    current = root
    for _ in range(120):
        current = current / "d"
        current.mkdir()
    (current / "query.sql").write_text("SELECT 1")

    previous_limit = sys.getrecursionlimit()
    try:
        sys.setrecursionlimit(80)
        result = fetch(str(root))
    finally:
        sys.setrecursionlimit(previous_limit)

    assert [file.path for file in result.files] == [f"{'d/' * 120}query.sql"]


def test_fetch_local_reports_descriptor_limit_instead_of_partial_success(tmp_path):
    import os
    import subprocess
    import sys

    if os.name != "posix":
        pytest.skip("resource limits are POSIX-specific")
    import resource

    _, hard_limit = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard_limit != resource.RLIM_INFINITY and hard_limit < 32:
        pytest.skip("hard file-descriptor limit is too low for a reliable subprocess test")

    root = tmp_path / "deep-source"
    root.mkdir()
    current = root
    for _ in range(80):
        current = current / "d"
        current.mkdir()
    (current / "query.sql").write_text("SELECT 1")

    script = """
import resource
import sys
from spa.crawler.fetcher import FetchError, fetch

soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
limit = 32 if hard == resource.RLIM_INFINITY else min(32, hard)
resource.setrlimit(resource.RLIMIT_NOFILE, (limit, hard))
try:
    fetch(sys.argv[1])
except FetchError as exc:
    print(exc)
else:
    raise SystemExit("crawler returned an incomplete result")
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(root)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout
    assert "file-descriptor limit" in completed.stdout
    assert "crawl did not complete" in completed.stdout


def test_fetch_local_closes_root_fd_when_initial_scan_hits_descriptor_limit(tmp_path, monkeypatch):
    import errno
    import os

    import spa.crawler.fetcher as fetcher

    root_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    opened_root_fds = []

    def open_root_without_symlinks(_root):
        descriptor = os.dup(root_fd)
        opened_root_fds.append(descriptor)
        return descriptor

    def fail_scandir(_descriptor):
        raise OSError(errno.EMFILE, "too many open files")

    monkeypatch.setattr(
        fetcher, "_open_directory_path_without_symlinks", open_root_without_symlinks
    )
    monkeypatch.setattr(fetcher.os, "scandir", fail_scandir)

    try:
        with pytest.raises(fetcher.FetchError, match="file-descriptor limit"):
            fetcher.fetch_local(tmp_path)

        assert len(opened_root_fds) == 1
        with pytest.raises(OSError):
            os.fstat(opened_root_fds[0])
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("max_files", [0, 1])
def test_fetch_local_respects_zero_and_positive_file_limits(tmp_path, max_files):
    (tmp_path / "a.sql").write_text("SELECT 1 FROM a")
    (tmp_path / "b.sql").write_text("SELECT 1 FROM b")

    result = fetch(str(tmp_path), max_files=max_files)

    assert len(result.files) == max_files


def test_fetch_local_file_limit_preserves_unchanged_files(tmp_path):
    first = tmp_path / "a.sql"
    first.write_text("SELECT 1 FROM a")
    known = fetch(str(tmp_path)).files[0].sha
    (tmp_path / "b.sql").write_text("SELECT 1 FROM b")

    result = fetch(str(tmp_path), known={"a.sql": known}, max_files=0)

    assert [(file.path, file.content) for file in result.files] == [("a.sql", None)]
    assert result.skipped_unchanged == 1


def test_fetch_local_zero_file_limit_does_not_read_new_files(tmp_path, monkeypatch):
    import os

    source = tmp_path / "project"
    source.mkdir()
    skipped = source / "a.sql"
    skipped.write_text("SELECT 1 FROM new_table")
    unchanged = source / "z.sql"
    unchanged.write_text("SELECT 1 FROM known_table")
    unchanged_sha = hashlib.sha256(unchanged.read_bytes()).hexdigest()
    original_open = os.open

    def reject_skipped_file(path, flags, *args, **kwargs):
        if Path(path).name == skipped.name:
            raise AssertionError("a new file beyond max_files was opened")
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", reject_skipped_file)

    result = fetch(str(source), known={"z.sql": unchanged_sha}, max_files=0)

    assert [(file.path, file.content) for file in result.files] == [("z.sql", None)]
    assert result.skipped_unchanged == 1


@pytest.mark.parametrize("max_files", [-1, True, 1.5, "2"])
def test_fetch_rejects_invalid_file_limits(tmp_path, max_files):
    with pytest.raises(ValueError, match="max_files must be a non-negative integer"):
        fetch(str(tmp_path), max_files=max_files)


class FakeResponse:
    def __init__(self, status, payload=None, content=b"", text="", headers=None):
        self.status_code, self._payload, self.content, self.text = status, payload, content, text
        self.headers = headers or {}
        self.closed = False

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start : start + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, routes):
        self.routes, self.seen, self.stream_flags = routes, [], []

    def get(self, url, headers=None, timeout=None, stream=False):
        self.seen.append((url, headers))
        self.stream_flags.append(stream)
        for key, resp in self.routes.items():
            if key in url:
                return resp.pop(0) if isinstance(resp, list) else resp
        return FakeResponse(404)


def _github_routes():
    a = b"SELECT x FROM ops.a"
    b = b"SELECT y FROM ops.b"

    def blob_sha(data):
        return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()

    tree = {
        "tree": [
            {"path": "sql/a.sql", "type": "blob", "sha": blob_sha(a), "size": len(a)},
            {"path": "sql/b.sql", "type": "blob", "sha": blob_sha(b), "size": len(b)},
            {"path": "docs", "type": "tree", "sha": "d"},
        ]
    }
    return {
        "/repos/acme/pipes/git/trees/main": FakeResponse(200, tree),
        "/repos/acme/pipes": FakeResponse(200, {"default_branch": "main"}),
        "/main/sql/a.sql": FakeResponse(200, content=a),
        "/main/sql/b.sql": FakeResponse(200, content=b),
    }


def test_fetch_github_uses_tree_shas_for_incremental():
    session = FakeSession(_github_routes())
    client = GitHubClient(session=session, token="t0k", sleep=lambda s: None)
    sha = _github_routes()["/repos/acme/pipes/git/trees/main"]._payload["tree"][0]["sha"]
    res = fetch("acme/pipes", known={"sql/a.sql": sha}, client=client)
    assert res.ref == "main" and res.skipped_unchanged == 1
    fetched = [f for f in res.files if f.content is not None]
    assert [f.path for f in fetched] == ["sql/b.sql"]
    assert not any("a.sql" in url and "raw" in url for url, _ in session.seen)
    assert session.seen[0][1]["Authorization"] == "Bearer t0k"


def test_fetch_github_rejects_blob_changed_after_tree_listing():
    routes = _github_routes()
    routes["/main/sql/b.sql"] = FakeResponse(200, content=b"SELECT changed FROM ops.b")
    client = GitHubClient(session=FakeSession(routes), token="", sleep=lambda _: None)

    with pytest.raises(FetchError, match="blob changed while fetching sql/b.sql"):
        fetch("acme/pipes", ref="main", client=client)


def test_fetch_github_zero_file_limit_does_not_download_blobs():
    session = FakeSession(_github_routes())

    result = fetch("acme/pipes", ref="main", max_files=0, client=GitHubClient(session=session))

    assert result.files == []
    assert len(session.seen) == 1  # tree listing only; no raw file request


def test_fetch_github_filters_env_files_before_downloading():
    routes = _github_routes()
    routes["/repos/acme/pipes/git/trees/main"]._payload["tree"].append(
        {"path": ".env", "type": "blob", "sha": "secret", "size": 20}
    )
    session = FakeSession(routes)

    result = fetch("acme/pipes", ref="main", client=GitHubClient(session=session))

    assert {file.path for file in result.files} == {"sql/a.sql", "sql/b.sql"}
    assert result.skipped_filtered == 1
    assert len(session.seen) == 3
    assert not any("/.env" in url for url, _ in session.seen)


def test_fetch_github_skips_symlink_blobs_before_downloading():
    routes = _github_routes()
    routes["/repos/acme/pipes/git/trees/main"]._payload["tree"].append(
        {
            "path": "docs/harmless-name.md",
            "type": "blob",
            "mode": "120000",
            "sha": "symlink-target",
            "size": 24,
        }
    )
    session = FakeSession(routes)

    result = fetch("acme/pipes", ref="main", client=GitHubClient(session=session))

    assert {file.path for file in result.files} == {"sql/a.sql", "sql/b.sql"}
    assert result.skipped_filtered == 1
    assert len(session.seen) == 3
    assert not any("harmless-name.md" in url for url, _ in session.seen)


def test_fetch_github_filters_credential_files_before_downloading():
    routes = _github_routes()
    tree = routes["/repos/acme/pipes/git/trees/main"]._payload["tree"]
    tree.extend(
        [
            {"path": ".netrc", "type": "blob", "sha": "private", "size": 20},
            {"path": ".ssh/id_rsa", "type": "blob", "sha": "private", "size": 20},
            {"path": "keys/service-account.json", "type": "blob", "sha": "private", "size": 20},
            {"path": "secrets/signing-key.pem", "type": "blob", "sha": "private", "size": 20},
            {
                "path": ".config/gcloud/application_default_credentials.json",
                "type": "blob",
                "sha": "private",
                "size": 20,
            },
            {"path": ".azure/accessTokens.json", "type": "blob", "sha": "private", "size": 20},
            {"path": ".docker/config.json", "type": "blob", "sha": "private", "size": 20},
            {"path": ".config/gh/hosts.yml", "type": "blob", "sha": "private", "size": 20},
            {"path": ".git-credentials", "type": "blob", "sha": "private", "size": 20},
            {"path": "terraform.tfstate", "type": "blob", "sha": "private", "size": 20},
            {"path": "terraform.tfstate.backup", "type": "blob", "sha": "private", "size": 20},
            {
                "path": ".terraform.d/credentials.tfrc.json",
                "type": "blob",
                "sha": "private",
                "size": 20,
            },
            {
                "path": ".terraform/plugins/provider.bin",
                "type": "blob",
                "sha": "private",
                "size": 20,
            },
        ]
    )
    session = FakeSession(routes)

    result = fetch("acme/pipes", ref="main", client=GitHubClient(session=session))

    assert {file.path for file in result.files} == {"sql/a.sql", "sql/b.sql"}
    assert result.skipped_filtered == 13
    assert len(session.seen) == 3
    assert not any(
        "/.netrc" in url
        or "/.ssh/id_rsa" in url
        or "service-account.json" in url
        or "signing-key.pem" in url
        or "application_default_credentials.json" in url
        or "/.azure/accessTokens.json" in url
        or "/.docker/config.json" in url
        or "/.config/gh/hosts.yml" in url
        or "/.git-credentials" in url
        or "terraform.tfstate" in url
        or "credentials.tfrc.json" in url
        or "/.terraform/" in url
        for url, _ in session.seen
    )


@pytest.mark.parametrize("retries", [0, -1, True, 1.5])
def test_github_client_rejects_invalid_retry_count(retries):
    with pytest.raises(ValueError, match="retries must be a positive integer"):
        GitHubClient(session=FakeSession({}), retries=retries)


def test_github_client_retries_5xx_and_reports_rate_limit():
    routes = {"/repos/acme/x": [FakeResponse(502), FakeResponse(200, {"default_branch": "dev"})]}
    client = GitHubClient(session=FakeSession(routes), token="", sleep=lambda s: None)
    assert client.default_branch("acme", "x") == "dev" and client.calls == 2
    limited = GitHubClient(
        session=FakeSession({"/repos": FakeResponse(403, text="API rate limit exceeded")}),
        token="",
        sleep=lambda s: None,
    )
    with pytest.raises(FetchError, match="rate limit"):
        limited.default_branch("acme", "x")
    with pytest.raises(FetchError, match="not found"):
        GitHubClient(session=FakeSession({}), token="").default_branch("acme", "private")


def test_github_client_retries_transient_connection_failures():
    class FlakySession(FakeSession):
        def __init__(self):
            super().__init__({"/repos/acme/x": FakeResponse(200, {"default_branch": "main"})})
            self.fail_once = True

        def get(self, url, headers=None, timeout=None):
            if self.fail_once:
                self.fail_once = False
                raise ConnectionError("temporary connection reset")
            return super().get(url, headers=headers, timeout=timeout)

    client = GitHubClient(session=FlakySession(), token="", sleep=lambda _: None)
    assert client.default_branch("acme", "x") == "main"
    assert client.calls == 2


def test_github_client_reports_exhausted_connection_failures():
    class OfflineSession(FakeSession):
        def get(self, url, headers=None, timeout=None):
            raise TimeoutError("network unavailable")

    client = GitHubClient(session=OfflineSession({}), retries=2, token="", sleep=lambda _: None)
    with pytest.raises(FetchError, match=r"network error \(TimeoutError\)"):
        client.default_branch("acme", "x")
    assert client.calls == 2


def test_github_client_encodes_branch_refs_and_raw_paths():
    routes = {
        "/git/trees/feature%2Fretry": FakeResponse(200, {"tree": []}),
        "/feature%2Fretry/docs/metric%20notes.md": FakeResponse(200, content=b"notes"),
    }
    session = FakeSession(routes)
    client = GitHubClient(session=session, token="", sleep=lambda _: None)

    assert client.tree("acme", "pipes", "feature/retry") == []
    assert client.raw("acme", "pipes", "feature/retry", "docs/metric notes.md") == b"notes"
    assert "/git/trees/feature%2Fretry?recursive=1" in session.seen[0][0]
    assert "/feature%2Fretry/docs/metric%20notes.md" in session.seen[1][0]


def test_github_raw_download_enforces_streamed_byte_limit():
    routes = {
        "/within-limit": FakeResponse(200, content=b"1234"),
        "/over-limit": FakeResponse(200, content=b"12345"),
        "/declared-too-large": FakeResponse(200, content=b"", headers={"Content-Length": "5"}),
        "/not-found": FakeResponse(404),
    }
    session = FakeSession(routes)
    client = GitHubClient(session=session, token="", sleep=lambda _: None)

    assert client.raw("acme", "pipes", "main", "within-limit", max_bytes=4) == b"1234"
    with pytest.raises(FetchError, match="4-byte download limit"):
        client.raw("acme", "pipes", "main", "over-limit", max_bytes=4)
    with pytest.raises(FetchError, match="4-byte download limit"):
        client.raw("acme", "pipes", "main", "declared-too-large", max_bytes=4)
    with pytest.raises(FetchError, match="not found"):
        client.raw("acme", "pipes", "main", "not-found", max_bytes=4)
    assert all(session.stream_flags)
    assert all(response.closed for response in routes.values())


def test_fetch_github_caps_blob_when_remote_size_changes(monkeypatch):
    monkeypatch.setattr("spa.crawler.fetcher.MAX_FILE_BYTES", 4)
    routes = _github_routes()
    routes["/repos/acme/pipes/git/trees/main"]._payload["tree"] = [
        {"path": "sql/a.sql", "type": "blob", "sha": "s1", "size": 4}
    ]
    routes["/main/sql/a.sql"] = FakeResponse(200, content=b"12345")
    session = FakeSession(routes)

    with pytest.raises(FetchError, match="4-byte download limit"):
        fetch("acme/pipes", ref="main", client=GitHubClient(session=session, token=""))
    assert session.stream_flags[-1]
    assert routes["/main/sql/a.sql"].closed


def test_truncated_tree_is_an_error():
    routes = {"/git/trees/": FakeResponse(200, {"truncated": True, "tree": []})}
    with pytest.raises(FetchError, match="truncated"):
        GitHubClient(session=FakeSession(routes), token="").tree("acme", "big", "main")


# ---------------------------------------------------------------- end to end


@pytest.fixture()
def repo(tmp_path):
    src = tmp_path / "src"
    (src / "etl").mkdir(parents=True)
    (src / "etl" / "daily.sql").write_text(PIPELINE_SQL)
    (src / "etl" / "report.sql").write_text(
        "SELECT t.channel, AVG(t.handle_seconds) AS aht, t.priority FROM tickets t "
        "WHERE t.is_test = FALSE GROUP BY t.channel, t.priority"
    )
    (src / "etl" / "conf.yaml").write_text("source: ops.orders\nlookback_days: 28\n")
    (src / "README.md").write_text("# Pipelines\n\nWrites `mart.daily_orders`.\n")
    return src


def test_run_crawl_stages_drafts_and_records_manifest(tmp_path, repo):
    kg = make_kg(tmp_path / "kg")
    manifest = tmp_path / "m.json"
    report = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)
    by_id = {a.node_id: a for a in report.artifacts}
    assert {"orders", "customers", "daily_orders"} <= set(by_id)
    assert by_id["tickets"].change_type == "update"  # known table, new columns
    assert by_id["report"].node_type == "sql-pattern"  # aggregates over known tables only
    meta, body = parse_markdown((kg / by_id["orders"].draft_path).read_text())
    assert meta["staging"]["change_type"] == "new"
    assert meta["staging"]["target_node"] == "core/tables/orders.md"
    assert meta["date_column"] == "order_date"
    assert "Read by `etl/daily.sql`" in body and "Mentioned in `etl/conf.yaml`" in body
    upd, _ = parse_markdown((kg / by_id["tickets"].draft_path).read_text())
    assert {"handle_seconds", "priority"} <= set(upd["columns"])
    assert upd["columns"]["ticket_id"] == "Primary key."  # live content preserved
    assert not (kg / "core" / "tables" / "orders.md").exists()  # never writes live nodes

    m = Manifest.load(manifest)
    assert len(m.crawls) == 1 and m.crawls[0].stats["by_category"]["sql"] == 2
    assert set(m.files[str(repo.resolve())]) == {
        "etl/daily.sql",
        "etl/report.sql",
        "etl/conf.yaml",
        "README.md",
    }


def test_crawled_table_draft_shows_source_files_for_each_column(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "first.sql").write_text("SELECT id, status FROM raw.orders")
    (repo / "second.sql").write_text("SELECT id, created_at FROM raw.orders")
    kg = make_kg(tmp_path / "kg")

    report = run_crawl(
        str(repo),
        kg_root=kg,
        manifest_path=tmp_path / "manifest.json",
        today=DAY,
    )

    orders = next(a for a in report.artifacts if a.node_id == "orders")
    _, body = parse_markdown((kg / orders.draft_path).read_text(encoding="utf-8"))
    assert "`id` was extracted from `first.sql`, `second.sql`" in body
    assert "`status` was extracted from `first.sql`" in body
    assert "`created_at` was extracted from `second.sql`" in body


def test_crawl_extraction_error_does_not_echo_source_values(tmp_path, repo, monkeypatch):
    from importlib import import_module

    crawl_module = import_module("spa.crawler.crawl")
    secret = "synthetic-private-value"

    def fail_extract(*_args, **_kwargs):
        raise RuntimeError(f"parser rejected token={secret}")

    monkeypatch.setattr(crawl_module, "extract", fail_extract)
    report = run_crawl(
        str(repo),
        kg_root=make_kg(tmp_path / "kg"),
        manifest_path=tmp_path / "manifest.json",
        dry_run=True,
        today=DAY,
    )

    assert report.record.errors
    assert all(secret not in error for error in report.record.errors)
    assert all("extraction failed (RuntimeError)" in error for error in report.record.errors)


def test_staged_drafts_pass_core_review_checks(tmp_path, repo):
    from spa.kg import review

    kg = make_kg(tmp_path / "kg")
    run_crawl(str(repo), kg_root=kg, manifest_path=tmp_path / "m.json", today=DAY)
    for draft in review.list_drafts(kg):
        problems = [p.message for p in review.check_draft(draft, kg)]
        assert not [p for p in problems if "staging" in p or "target_node" in p], (
            draft.id,
            problems,
        )


def test_incremental_recrawl_and_force(tmp_path, repo):
    kg = make_kg(tmp_path / "kg")
    manifest = tmp_path / "m.json"
    run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)
    again = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)
    assert again.record.stats["fetched"] == 0 and again.record.stats["unchanged"] == 4
    assert again.artifacts == []
    assert again.record.crawl_id.endswith("-002")
    (repo / "etl" / "daily.sql").write_text(
        PIPELINE_SQL.replace("r.amount", "r.amount, o2.extra_col")
    )
    changed = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)
    assert changed.record.stats["fetched"] == 1
    forced = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, force=True, today=DAY)
    assert forced.record.stats["fetched"] == 4


def test_transform_change_reprocesses_files_and_limited_runs_progress(tmp_path, repo, monkeypatch):
    from importlib import import_module

    crawl_module = import_module("spa.crawler.crawl")
    fingerprint = "transform-v1"
    monkeypatch.setattr(crawl_module, "_transformation_fingerprint", lambda _dialect: fingerprint)
    kg = make_kg(tmp_path / "kg")
    manifest = tmp_path / "m.json"

    first = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, max_files=1, today=DAY)
    assert first.record.stats["fetched"] == 1
    fingerprint = "transform-v2"

    second = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, max_files=1, today=DAY)
    third = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, max_files=1, today=DAY)
    fourth = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, max_files=1, today=DAY)
    fifth = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, max_files=1, today=DAY)

    assert [r.record.stats["fetched"] for r in (second, third, fourth, fifth)] == [1, 1, 1, 1]
    assert second.record.stats["fingerprint_invalidated"] == 1
    assert all(r.record.stats["fingerprint_invalidated"] == 0 for r in (third, fourth, fifth))
    stored = Manifest.load(manifest)
    assert set(stored.known_shas(str(repo.resolve()), fingerprint)) == {
        "README.md",
        "etl/conf.yaml",
        "etl/daily.sql",
        "etl/report.sql",
    }


def test_failed_extraction_is_retried_and_not_cached(tmp_path, repo, monkeypatch):
    from importlib import import_module

    crawl_module = import_module("spa.crawler.crawl")
    original_extract = crawl_module.extract
    failed = {"etl/daily.sql"}

    def selective_extract(path, *args, **kwargs):
        if path in failed:
            raise RuntimeError("synthetic failure")
        return original_extract(path, *args, **kwargs)

    monkeypatch.setattr(crawl_module, "extract", selective_extract)
    manifest = tmp_path / "m.json"
    kg = make_kg(tmp_path / "kg")
    report = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)
    stored = Manifest.load(manifest)
    key = str(repo.resolve())

    assert "etl/daily.sql" not in stored.known_shas(key)
    assert report.record.errors
    failed.clear()
    retried = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)

    assert retried.record.stats["fetched"] == 1
    assert "etl/daily.sql" in Manifest.load(manifest).known_shas(key)


def test_legacy_manifest_files_are_invalidated_once(tmp_path, repo, monkeypatch):
    from importlib import import_module

    crawl_module = import_module("spa.crawler.crawl")
    monkeypatch.setattr(crawl_module, "_transformation_fingerprint", lambda _dialect: "v1")
    manifest_path = tmp_path / "m.json"
    manifest_path.write_text(
        json.dumps({"version": 1, "crawls": [], "files": {str(repo.resolve()): {}}}),
        encoding="utf-8",
    )
    report = run_crawl(
        str(repo), kg_root=make_kg(tmp_path / "kg"), manifest_path=manifest_path, today=DAY
    )
    assert report.record.stats["fetched"] == 4
    assert len(Manifest.load(manifest_path).known_shas(str(repo.resolve()), "v1")) == 4


def test_recrawl_merges_new_columns_into_existing_draft(tmp_path, repo):
    kg = make_kg(tmp_path / "kg")
    manifest = tmp_path / "m.json"
    run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)
    draft = kg / "_staged" / "tables" / "orders.md"
    edited = draft.read_text().replace(
        "order_date: 'TODO: describe'", "order_date: Order date (reviewed)."
    )
    draft.write_text(edited)
    (repo / "etl" / "more.sql").write_text("SELECT o.discount FROM ops.orders o")
    run_crawl(str(repo), kg_root=kg, manifest_path=manifest, today=DAY)
    meta, _ = parse_markdown(draft.read_text())
    assert meta["columns"]["order_date"] == "Order date (reviewed)."  # reviewer edit kept
    assert "discount" in meta["columns"]


def test_atomic_draft_write_preserves_existing_file_on_replace_failure(tmp_path, monkeypatch):
    from spa.crawler import generator

    draft = tmp_path / "_staged" / "tables" / "orders.md"
    draft.parent.mkdir(parents=True)
    draft.write_text("reviewed draft", encoding="utf-8")

    def fail_replace(_source, _destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(generator.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        generator._write_text_atomic(draft, "new draft")

    assert draft.read_text(encoding="utf-8") == "reviewed draft"
    assert list(draft.parent.iterdir()) == [draft]


def test_dry_run_writes_nothing(tmp_path, repo):
    kg = make_kg(tmp_path / "kg")
    manifest = tmp_path / "m.json"
    report = run_crawl(str(repo), kg_root=kg, manifest_path=manifest, dry_run=True, today=DAY)
    assert report.facts and report.artifacts == []
    assert not manifest.exists()
    assert not list((kg / "_staged").rglob("*.md"))


def test_manifest_status_refresh(tmp_path, repo):
    kg = make_kg(tmp_path / "kg")
    manifest_path = tmp_path / "m.json"
    run_crawl(str(repo), kg_root=kg, manifest_path=manifest_path, today=DAY)
    m = Manifest.load(manifest_path)
    arts = {a.node_id: a for a in m.crawls[0].artifacts}
    (kg / arts["orders"].draft_path).rename(kg / "core" / "tables" / "orders.md")  # "promoted"
    (kg / arts["customers"].draft_path).rename(kg / "_staged" / "_rejected" / "customers.md")
    (kg / arts["daily_orders"].draft_path).unlink()
    assert m.refresh_status(kg) == 3
    assert arts["orders"].status == "promoted"
    assert arts["customers"].status == "rejected"
    assert arts["daily_orders"].status == "removed"
    row = m.summary()[0]
    assert row["promoted"] == 1 and row["rejected"] == 1
    m.save(manifest_path)
    assert Manifest.load(manifest_path).crawls[0].artifacts[0].status in {
        "promoted",
        "rejected",
        "removed",
        "staged",
    }


def test_manifest_default_path_from_env(monkeypatch, tmp_path):
    from spa.crawler.manifest import default_manifest_path

    monkeypatch.setenv("SPA_CRAWL_MANIFEST", str(tmp_path / "x.json"))
    assert default_manifest_path() == tmp_path / "x.json"
    monkeypatch.delenv("SPA_CRAWL_MANIFEST")
    monkeypatch.setenv("SPA_HOME", str(tmp_path / "home"))
    assert default_manifest_path() == tmp_path / "home" / "crawl" / "crawl_manifest.json"


def test_github_crawl_end_to_end_with_mock(tmp_path):
    kg = make_kg(tmp_path / "kg")
    client = GitHubClient(session=FakeSession(_github_routes()), token="", sleep=lambda s: None)
    report = run_crawl(
        "acme/pipes", kg_root=kg, manifest_path=tmp_path / "m.json", client=client, today=DAY
    )
    assert report.record.source == "github:acme/pipes" and report.record.ref == "main"
    assert {a.node_id for a in report.artifacts} == {"a", "b"}
    assert report.record.stats["api_calls"] >= 3


# ---------------------------------------------------------------- CLI


def test_cli_crawl_list_show(tmp_path, repo, capsys):
    cli = load_script("crawl_github")
    kg = make_kg(tmp_path / "kg")
    base = ["--manifest", str(tmp_path / "m.json"), "--kg-root", str(kg)]
    assert cli.main(base + ["crawl", str(repo), "--dry-run"]) == 0
    assert "(dry run)" in capsys.readouterr().out
    assert cli.main(base + ["crawl", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "staged new" in out and "spa kg review" in out
    assert cli.main(base + ["list"]) == 0
    listing = capsys.readouterr().out
    crawl_id = listing.splitlines()[1].split()[0]
    assert cli.main(base + ["show", crawl_id]) == 0
    assert json.loads(capsys.readouterr().out)["crawl_id"] == crawl_id
    assert cli.main(base + ["show", "crawl-nope"]) == 1


def test_cli_reports_fetch_errors(tmp_path, capsys):
    cli = load_script("crawl_github")
    assert (
        cli.main(["--manifest", str(tmp_path / "m.json"), "crawl", str(tmp_path / "missing" / "x")])
        == 2
    )


def test_generated_yaml_is_plain(tmp_path, repo):
    kg = make_kg(tmp_path / "kg")
    run_crawl(str(repo), kg_root=kg, manifest_path=tmp_path / "m.json", today=DAY)
    text = (kg / "_staged" / "tables" / "orders.md").read_text()
    assert "last_verified: 2026-01-10" in text
    assert yaml.safe_load(text.split("---")[1])["alias"]


def test_split_statements_ignores_quotes_and_semicolons_in_comments():
    from spa.crawler.extract import extract_sql, split_statements

    sql = (
        "-- don't count test rows; they skew AHT\n"
        "SELECT a FROM t1;\n"
        "/* it's the second; query */ SELECT b FROM t2 WHERE s = 'x;y';\n"
        "SELECT c FROM t3"
    )
    parts = split_statements(sql)
    assert len(parts) == 3
    assert parts[1].endswith("WHERE s = 'x;y'") and parts[2] == "SELECT c FROM t3"
    assert {"t1", "t2", "t3"} <= set(extract_sql(sql).source_tables)
    # One apostrophe in a comment used to open a "string" that swallowed the rest of the file.
    lone = "-- don't count test rows\nSELECT a FROM t1;\nSELECT b FROM t2"
    assert split_statements(lone)[1:] == ["SELECT b FROM t2"]
