"""Fetch files from a local directory or a public GitHub repository.

A source is either a filesystem path or a GitHub reference (`owner/repo` or
`https://github.com/owner/repo`). For GitHub, the recursive tree API lists every blob with
its git SHA in one call, so files whose SHA is already in the crawl manifest are skipped
without downloading. Credential directories, key files, and environment files are filtered before
reads or downloads. The local crawler also skips files with multiple hard links. `GITHUB_TOKEN` is
used when set (higher rate limits); no token is needed for public repositories. The HTTP session is
injectable for tests.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import stat
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

GITHUB_API = "https://api.github.com"
GITHUB_RAW = "https://raw.githubusercontent.com"
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".idea",
    ".terraform",
    ".vscode",
    "target",
}
SKIP_SENSITIVE_DIRS = {".aws", ".azure", ".docker", ".ssh", ".kube", ".terraform.d"}
SENSITIVE_NAMES = {
    ".dockerconfigjson",
    ".git-credentials",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "accesstokens.json",
    "access_tokens.db",
    "application_default_credentials.json",
    "azureprofile.json",
    "credentials",
    "credentials.json",
    "credentials.db",
    "credentials.tfrc.json",
    "token.json",
    "msal_token_cache.bin",
    "msal_token_cache.json",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "id_rsa",
    "service-account.json",
}
SENSITIVE_SUFFIXES = {".jks", ".key", ".keystore", ".p12", ".p8", ".pem", ".pfx"}
MAX_FILE_BYTES = 512 * 1024
HAS_SECURE_LOCAL_TRAVERSAL = (
    os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.stat in os.supports_follow_symlinks
    and os.scandir in os.supports_fd
    and hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY")
)
GITHUB_RE = re.compile(r"^(?:https?://github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


class FetchError(RuntimeError):
    pass


def _raise_if_descriptor_limit(exc: OSError) -> None:
    if exc.errno in {errno.EMFILE, errno.ENFILE}:
        raise FetchError(
            "local crawl reached the operating-system file-descriptor limit; "
            "the crawl did not complete"
        ) from exc


@dataclass
class SourceFile:
    path: str  # posix path relative to the source root
    sha: str  # git blob SHA for GitHub, sha256 of the bytes for local files
    size: int
    content: str | None = None  # None until loaded (or when skipped as unchanged)


@dataclass
class FetchResult:
    source: str
    ref: str
    files: list[SourceFile] = field(default_factory=list)
    skipped_unchanged: int = 0
    skipped_filtered: int = 0
    api_calls: int = 0


def parse_github(source: str) -> tuple[str, str] | None:
    """(owner, repo) for a GitHub reference, None for anything that looks like a path."""
    if Path(source).expanduser().exists():
        return None
    m = GITHUB_RE.match(source.strip())
    return (m.group(1), m.group(2)) if m else None


def wanted(path: str, include: Iterable[str] | None = None, subpath: str = "") -> bool:
    p = PurePosixPath(path)
    lowered_parts = {part.lower() for part in p.parts}
    filename = p.name.lower()
    if (
        any(part == ".env" or part.startswith(".env.") for part in lowered_parts)
        or lowered_parts.intersection(SKIP_SENSITIVE_DIRS)
        or filename in SENSITIVE_NAMES
        or tuple(part.lower() for part in p.parts[-3:]) == (".config", "gh", "hosts.yml")
        or p.suffix.lower() in SENSITIVE_SUFFIXES
        or filename.endswith((".tfstate", ".tfstate.backup"))
        or filename.startswith("service-account-")
        or filename.endswith("-service-account.json")
    ):
        return False
    if any(part.lower() in SKIP_DIRS for part in p.parts[:-1]):
        return False
    if subpath and not (path == subpath or path.startswith(subpath.rstrip("/") + "/")):
        return False
    if include:
        return p.suffix.lower() in {
            s.lower() if s.startswith(".") else f".{s.lower()}" for s in include
        }
    return True


def _decode(data: bytes) -> str | None:
    if b"\x00" in data[:4096]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _git_blob_sha(data: bytes) -> str:
    """Return Git's SHA-1 for a blob payload, including its object header."""
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def _validate_max_files(max_files: int | None) -> None:
    if max_files is not None and (
        not isinstance(max_files, int) or isinstance(max_files, bool) or max_files < 0
    ):
        raise ValueError("max_files must be a non-negative integer or None")


def _open_directory_path_without_symlinks(root: Path) -> int:
    """Open every directory component from the filesystem root without following links."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(root.anchor, flags)
    try:
        for part in root.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except OSError:
        os.close(descriptor)
        raise


def fetch_local(
    root: Path,
    known: dict[str, str] | None = None,
    include: Iterable[str] | None = None,
    subpath: str = "",
    max_files: int | None = None,
) -> FetchResult:
    _validate_max_files(max_files)
    root = Path(root).expanduser().resolve()
    if not HAS_SECURE_LOCAL_TRAVERSAL:
        raise FetchError("secure local crawling requires dir_fd and no-follow support")
    try:
        root_fd = _open_directory_path_without_symlinks(root)
    except OSError as exc:
        _raise_if_descriptor_limit(exc)
        raise FetchError(f"cannot open local source directory safely: {root}") from exc
    known = known or {}
    result = FetchResult(source=str(root), ref="local")
    fetched_count = 0

    try:
        stack: list[tuple[int, str, list[str], int]] = []

        def push_directory(directory_fd: int, parent: str) -> None:
            try:
                with os.scandir(directory_fd) as entries:
                    names = sorted(entry.name for entry in entries)
            except OSError as exc:
                os.close(directory_fd)
                _raise_if_descriptor_limit(exc)
                result.skipped_filtered += 1
                return
            stack.append((directory_fd, parent, names, 0))

        push_directory(root_fd, "")
        while stack:
            directory_fd, parent, names, index = stack[-1]
            if index >= len(names):
                stack.pop()
                os.close(directory_fd)
                continue
            name = names[index]
            stack[-1] = (directory_fd, parent, names, index + 1)
            rel = f"{parent}/{name}" if parent else name
            try:
                discovered = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except OSError:
                result.skipped_filtered += 1
                continue
            if stat.S_ISDIR(discovered.st_mode):
                child_fd = -1
                try:
                    child_fd = os.open(
                        name,
                        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                        dir_fd=directory_fd,
                    )
                    opened = os.fstat(child_fd)
                    if (opened.st_dev, opened.st_ino) != (discovered.st_dev, discovered.st_ino):
                        result.skipped_filtered += 1
                        continue
                    directory_fd_to_push = child_fd
                    child_fd = -1
                    push_directory(directory_fd_to_push, rel)
                except OSError as exc:
                    _raise_if_descriptor_limit(exc)
                    result.skipped_filtered += 1
                finally:
                    if child_fd >= 0:
                        os.close(child_fd)
                continue
            if not stat.S_ISREG(discovered.st_mode):
                if stat.S_ISLNK(discovered.st_mode):
                    result.skipped_filtered += 1
                continue
            if discovered.st_nlink > 1:
                result.skipped_filtered += 1
                continue
            if not wanted(rel, include, subpath):
                result.skipped_filtered += 1
                continue
            if discovered.st_size > MAX_FILE_BYTES:
                result.skipped_filtered += 1
                continue
            if max_files is not None and fetched_count >= max_files and rel not in known:
                continue
            try:
                fd = os.open(
                    name,
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                    dir_fd=directory_fd,
                )
                try:
                    opened = os.fstat(fd)
                    if (
                        not stat.S_ISREG(opened.st_mode)
                        or opened.st_nlink > 1
                        or (opened.st_dev, opened.st_ino) != (discovered.st_dev, discovered.st_ino)
                        or opened.st_size > MAX_FILE_BYTES
                    ):
                        result.skipped_filtered += 1
                        continue
                    with os.fdopen(fd, "rb") as stream:
                        fd = -1
                        data = stream.read(MAX_FILE_BYTES + 1)
                finally:
                    if fd >= 0:
                        os.close(fd)
            except OSError as exc:
                _raise_if_descriptor_limit(exc)
                result.skipped_filtered += 1
                continue
            if len(data) > MAX_FILE_BYTES:
                result.skipped_filtered += 1
                continue
            sha = hashlib.sha256(data).hexdigest()
            if known.get(rel) == sha:
                result.skipped_unchanged += 1
                result.files.append(SourceFile(rel, sha, len(data)))
                continue
            if max_files is not None and fetched_count >= max_files:
                continue
            text = _decode(data)
            if text is None:
                result.skipped_filtered += 1
                continue
            result.files.append(SourceFile(rel, sha, len(data), text))
            fetched_count += 1
    finally:
        for directory_fd, _, _, _ in stack:
            os.close(directory_fd)
    return result


class GitHubClient:
    """Minimal REST client: one tree listing plus raw downloads, with retry on 5xx/429."""

    def __init__(
        self,
        session: Any = None,
        token: str | None = None,
        retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if session is None:
            try:
                import requests
            except ImportError as e:
                raise FetchError("crawling GitHub needs `pip install requests`") from e
            session = requests.Session()
        if not isinstance(retries, int) or isinstance(retries, bool) or retries < 1:
            raise ValueError("retries must be a positive integer")
        self.session = session
        self.retries = retries
        self.sleep = sleep
        self.calls = 0
        token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        self.headers = {"Accept": "application/vnd.github+json"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"

    def _get(self, url: str, raw: bool = False, max_bytes: int | None = None):
        if max_bytes is not None and (
            not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes < 0
        ):
            raise ValueError("max_bytes must be a non-negative integer or None")
        last = None
        for attempt in range(self.retries):
            self.calls += 1
            try:
                options = {"stream": True} if raw and max_bytes is not None else {}
                resp = self.session.get(url, headers=self.headers, timeout=30, **options)
            except Exception as e:
                request_error = type(e).__module__.split(".", 1)[0] == "requests"
                if (
                    not isinstance(e, (ConnectionError, TimeoutError, OSError))
                    and not request_error
                ):
                    raise
                last = f"network error ({type(e).__name__})"
                if attempt + 1 == self.retries:
                    break
                self.sleep(2**attempt)
                continue
            if resp.status_code == 200:
                if raw and max_bytes is not None:
                    return self._read_bounded(resp, max_bytes)
                return resp.content if raw else resp.json()
            try:
                headers = getattr(resp, "headers", {})
                rate_limited = headers.get("X-RateLimit-Remaining") == "0"
                if not (raw and max_bytes is not None):
                    rate_limited = rate_limited or "rate limit" in resp.text.lower()
                if resp.status_code in (403, 429) and rate_limited:
                    raise FetchError("GitHub rate limit hit; set GITHUB_TOKEN or try later")
                if resp.status_code == 404:
                    raise FetchError(f"not found: {url} (private repo or wrong ref?)")
                last = f"HTTP {resp.status_code}"
                if resp.status_code < 500 and resp.status_code != 429:
                    break
            finally:
                close = getattr(resp, "close", None)
                if callable(close):
                    close()
            self.sleep(2**attempt)
        raise FetchError(f"GET {url} failed: {last}")

    @staticmethod
    def _read_bounded(resp: Any, max_bytes: int) -> bytes:
        """Read a streamed response without buffering more than the configured limit."""
        try:
            content_length = getattr(resp, "headers", {}).get("Content-Length")
            try:
                if content_length is not None and int(content_length) > max_bytes:
                    raise FetchError(f"GitHub file exceeds the {max_bytes}-byte download limit")
            except ValueError:
                pass

            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=min(64 * 1024, max_bytes + 1)):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise FetchError(f"GitHub file exceeds the {max_bytes}-byte download limit")
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            close = getattr(resp, "close", None)
            if callable(close):
                close()

    def default_branch(self, owner: str, repo: str) -> str:
        return self._get(f"{GITHUB_API}/repos/{owner}/{repo}")["default_branch"]

    def tree(self, owner: str, repo: str, ref: str) -> list[dict]:
        encoded_ref = quote(ref, safe="")
        data = self._get(f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/{encoded_ref}?recursive=1")
        if data.get("truncated"):
            raise FetchError("tree listing truncated by GitHub; crawl a --path subfolder instead")
        return [t for t in data.get("tree", []) if t.get("type") == "blob"]

    def raw(
        self, owner: str, repo: str, ref: str, path: str, max_bytes: int | None = None
    ) -> bytes:
        encoded_ref = quote(ref, safe="")
        encoded_path = quote(path, safe="/")
        return self._get(
            f"{GITHUB_RAW}/{owner}/{repo}/{encoded_ref}/{encoded_path}",
            raw=True,
            max_bytes=max_bytes,
        )


def fetch_github(
    owner: str,
    repo: str,
    ref: str | None = None,
    known: dict[str, str] | None = None,
    include: Iterable[str] | None = None,
    subpath: str = "",
    max_files: int | None = None,
    client: GitHubClient | None = None,
) -> FetchResult:
    _validate_max_files(max_files)
    client = client or GitHubClient()
    ref = ref or client.default_branch(owner, repo)
    known = known or {}
    result = FetchResult(source=f"github:{owner}/{repo}", ref=ref)
    fetched_count = 0
    for blob in sorted(client.tree(owner, repo, ref), key=lambda b: b["path"]):
        path, sha, size = blob["path"], blob["sha"], int(blob.get("size") or 0)
        # Git trees encode symlinks as blobs with mode 120000. Never fetch their raw
        # paths: a link with an innocuous name can resolve to credentials or local state.
        if (
            blob.get("mode") == "120000"
            or not wanted(path, include, subpath)
            or size > MAX_FILE_BYTES
        ):
            result.skipped_filtered += 1
            continue
        if known.get(path) == sha:
            result.skipped_unchanged += 1
            result.files.append(SourceFile(path, sha, size))
            continue
        if max_files is not None and fetched_count >= max_files:
            break
        data = client.raw(owner, repo, ref, path, max_bytes=MAX_FILE_BYTES)
        if _git_blob_sha(data) != sha:
            raise FetchError(f"GitHub blob changed while fetching {path}; retry the crawl")
        text = _decode(data)
        if text is None:
            result.skipped_filtered += 1
            continue
        result.files.append(SourceFile(path, sha, size, text))
        fetched_count += 1
    result.api_calls = client.calls
    return result


def source_key(source: str) -> str:
    """Stable manifest key for a source: `github:owner/repo` or the resolved local path."""
    gh = parse_github(source)
    if gh:
        return f"github:{gh[0]}/{gh[1]}"
    return str(Path(source).expanduser().resolve())


def fetch(
    source: str,
    ref: str | None = None,
    known: dict[str, str] | None = None,
    include: Iterable[str] | None = None,
    subpath: str = "",
    max_files: int | None = None,
    client: GitHubClient | None = None,
) -> FetchResult:
    gh = parse_github(source)
    if gh:
        return fetch_github(gh[0], gh[1], ref, known, include, subpath, max_files, client)
    return fetch_local(Path(source), known, include, subpath, max_files)
