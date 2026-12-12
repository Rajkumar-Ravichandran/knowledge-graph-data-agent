"""Archive an output file somewhere durable, then verify it arrived intact.

Outputs are ephemeral and never committed. Two backends:

- `local` (default): copies to `$SPA_ARCHIVE_DIR` (default `~/.spa/archive`) under
  `<kind>/<YYYY-MM-DD>/<filename>` and checks size and sha256.
- `s3` (optional): uploads with boto3 (`pip install boto3`) to `$SPA_ARCHIVE_BUCKET` under
  `$SPA_ARCHIVE_PREFIX/<kind>/<YYYY-MM-DD>/<filename>`, using the normal AWS credential chain
  (or `$SPA_ARCHIVE_AWS_PROFILE`), then checks the stored object's size.

Pick the backend with `$SPA_ARCHIVE_BACKEND` or `backend=`. Existing objects are never
overwritten unless `overwrite=True`: local files are created with O_EXCL|O_NOFOLLOW (so a
planted symlink at the destination is refused, not followed) and S3 uploads are conditional
(`IfNoneMatch='*'`). Only regular files under the output directory (`$SPA_HOME/output`) can
be archived, so the archive cannot be used to copy other files off the machine.

    python -m spa.integrations.archive output/rca/2026-01-15.md --kind rca
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from spa.paths import output_dir, spa_home

KIND_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


class ArchiveError(RuntimeError):
    pass


@dataclass
class ArchiveResult:
    backend: str
    location: str
    bytes: int
    sha256: str


class Backend(Protocol):
    name: str

    def store(self, src: Path, key: str, overwrite: bool) -> str: ...

    def size(self, key: str) -> int: ...


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_key(kind: str, src: Path, today: dt.date | None = None) -> str:
    if not KIND_RE.match(kind):
        raise ArchiveError(f"kind {kind!r} must be a short lowercase slug, e.g. rca or adhoc")
    return f"{kind}/{(today or dt.date.today()).isoformat()}/{src.name}"


class LocalBackend:
    name = "local"

    def __init__(self, root: Path | None = None):
        self.root = Path(root or os.environ.get("SPA_ARCHIVE_DIR") or spa_home() / "archive")

    def store(self, src: Path, key: str, overwrite: bool) -> str:
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.parent.resolve() != (self.root.resolve() / key).parent:
            raise ArchiveError(f"{dest.parent} is redirected by a symlink; refusing to write")
        try:
            source_fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except OSError:
            raise ArchiveError(f"{src} is not a regular file") from None
        if not stat.S_ISREG(os.fstat(source_fd).st_mode):
            os.close(source_fd)
            raise ArchiveError(f"{src} is not a regular file")
        target = dest.with_name(f".{dest.name}.partial") if overwrite else dest
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(target, flags, 0o600)
        except FileExistsError:
            os.close(source_fd)
            raise ArchiveError(
                f"{target} already exists; pass overwrite=True to replace it"
            ) from None
        try:
            with os.fdopen(fd, "wb") as out, os.fdopen(source_fd, "rb") as inp:
                source_fd = -1
                for chunk in iter(lambda: inp.read(1 << 20), b""):
                    out.write(chunk)
            if overwrite:
                os.replace(target, dest)  # replaces a symlink itself, never its target
        except BaseException:
            if source_fd >= 0:
                os.close(source_fd)
            target.unlink(missing_ok=True)
            raise
        return str(dest)

    def size(self, key: str) -> int:
        return (self.root / key).stat().st_size

    def sha256(self, key: str) -> str:
        return _sha256(self.root / key)


class S3Backend:
    name = "s3"

    def __init__(self, bucket: str | None = None, prefix: str | None = None, client: Any = None):
        self.bucket = bucket or os.environ.get("SPA_ARCHIVE_BUCKET", "")
        if not self.bucket:
            raise ArchiveError("set SPA_ARCHIVE_BUCKET to use the s3 archive backend")
        self.prefix = (
            prefix if prefix is not None else os.environ.get("SPA_ARCHIVE_PREFIX", "data-agent")
        ).strip("/")
        if client is None:
            try:
                import boto3
            except ImportError as e:
                raise ArchiveError("the s3 archive backend needs `pip install boto3`") from e
            profile = os.environ.get("SPA_ARCHIVE_AWS_PROFILE") or None
            client = boto3.Session(profile_name=profile).client("s3")
        self.client = client

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def store(self, src: Path, key: str, overwrite: bool) -> str:
        location = f"s3://{self.bucket}/{self._key(key)}"
        extra = {} if overwrite else {"IfNoneMatch": "*"}  # S3 refuses if the key exists
        try:
            with src.open("rb") as body:
                self.client.put_object(Bucket=self.bucket, Key=self._key(key), Body=body, **extra)
        except Exception as e:
            code = str(getattr(e, "response", {}).get("Error", {}).get("Code", ""))
            if code in {"PreconditionFailed", "412", "ConditionalRequestConflict"}:
                raise ArchiveError(f"{location} exists; pass overwrite=True") from None
            raise ArchiveError(
                f"cannot upload to {location} (credentials expired?): {type(e).__name__}"
            ) from None
        return location

    def size(self, key: str) -> int:
        location = f"s3://{self.bucket}/{self._key(key)}"
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=self._key(key))
        except Exception as e:
            raise ArchiveError(
                f"cannot verify archived object at {location}: {type(e).__name__}"
            ) from None
        return int(head["ContentLength"])


def get_backend(name: str | None = None) -> Backend:
    name = (name or os.environ.get("SPA_ARCHIVE_BACKEND") or "local").lower()
    if name == "local":
        return LocalBackend()
    if name == "s3":
        return S3Backend()
    raise ArchiveError(f"unknown archive backend {name!r}; use local or s3")


def _checked_source(src: Path, root: Path) -> Path:
    """`src` resolved, if it is a regular file (not a symlink) inside `root`."""
    if src.is_symlink() or not src.is_file():
        raise ArchiveError(f"{src} is not a file")
    resolved = src.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ArchiveError(f"{src} is outside {root}; only agent outputs can be archived")
    return resolved


def archive_output(
    path: str | Path,
    kind: str,
    backend: Backend | str | None = None,
    overwrite: bool = False,
    today: dt.date | None = None,
    source_root: Path | None = None,
) -> ArchiveResult:
    src = _checked_source(Path(path), Path(source_root or output_dir()))
    store = (
        backend if backend is not None and not isinstance(backend, str) else get_backend(backend)
    )
    key = archive_key(kind, src, today)
    expected, digest = src.stat().st_size, _sha256(src)
    location = store.store(src, key, overwrite)
    stored = store.size(key)
    if stored != expected:
        raise ArchiveError(
            f"verification failed: {location} has {stored} bytes, expected {expected}"
        )
    if hasattr(store, "sha256") and store.sha256(key) != digest:
        raise ArchiveError(f"verification failed: {location} checksum differs")
    return ArchiveResult(store.name, location, stored, digest)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Archive an output file and verify it.")
    ap.add_argument("path")
    ap.add_argument("--kind", required=True, help="e.g. rca, business-review, adhoc")
    ap.add_argument("--backend", choices=["local", "s3"], default=None)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    try:
        res = archive_output(args.path, args.kind, args.backend, args.overwrite)
    except ArchiveError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"archived to {res.location} ({res.bytes} bytes, sha256 {res.sha256[:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
