"""Build and verify deterministic, portable snapshots of approved knowledge graph content."""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from spa.errors import SpaError
from spa.kg.index import index_is_current
from spa.kg.loader import Graph, _open_root_fd, load_graph
from spa.kg.validate import validate

BUNDLE_FORMAT = "spa-knowledge-graph-bundle"
BUNDLE_VERSION = 1
MANIFEST_NAME = "manifest.json"
ROOT_DOCS = frozenset({"INDEX.md", "SCHEMA.md", "README.md", "TARGETS.md", "SOURCES.md"})
MAX_FILES = 5000
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _content_root(files: list[dict[str, Any]]) -> str:
    return hashlib.sha256(_canonical_json(files)).hexdigest()


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SpaError(f"bundle manifest contains duplicate JSON key: {key}")
        result[key] = value
    return result


def _validate_graph(root: Path) -> tuple[Graph, int]:
    if root.is_symlink() or not root.is_dir():
        raise SpaError("knowledge graph root must be a real directory")
    graph = load_graph(root)
    if graph.errors:
        first_path, first_message = graph.errors[0]
        raise SpaError(f"knowledge graph cannot be bundled: {first_path}: {first_message}")
    report = validate(root=root)
    if not report.ok(strict=True):
        raise SpaError(f"knowledge graph has {len(report.errors(strict=True))} blocking issue(s)")
    for name in ROOT_DOCS:
        candidate = root / name
        if candidate.is_symlink():
            raise SpaError(f"knowledge graph root file must not be a symlink: {name}")
        if candidate.exists() and not candidate.is_file():
            raise SpaError(f"knowledge graph root file must be regular: {name}")
    if (root / "INDEX.md").exists() and not index_is_current(root):
        raise SpaError("knowledge graph index is stale; run `spa kg index` before packing")
    if not report.n_nodes:
        raise SpaError("knowledge graph has no typed nodes to bundle")
    return graph, report.n_nodes


def _read_root_doc(root_fd: int, name: str) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SpaError(f"knowledge graph root file is not regular: {name}")
        with os.fdopen(os.dup(fd), "rb") as stream:
            return stream.read(MAX_FILE_BYTES + 1)
    finally:
        os.close(fd)


def _safe_member_path(name: str) -> str:
    if not isinstance(name, str) or not name or "\\" in name:
        raise SpaError("bundle contains an invalid path")
    path = PurePosixPath(name)
    parts = path.parts
    if path.is_absolute() or not parts or any(part in {"", ".", ".."} for part in parts):
        raise SpaError("bundle contains an unsafe path")
    if path.as_posix() != name or len(name.encode("utf-8")) > 512:
        raise SpaError("bundle contains a non-canonical path")
    if len(parts) == 1 and name in ROOT_DOCS:
        return name
    if len(parts) >= 2 and parts[0] in {
        "core",
        "methodology",
        "context",
        "log",
        "domains",
        "dimension-values",
        "reference",
    }:
        if any(part.startswith("_") for part in parts):
            raise SpaError("bundle cannot contain staged or template files")
        if path.suffix == ".md":
            return name
    raise SpaError("bundle contains a path outside the approved knowledge graph")


def pack_knowledge_graph(graph_root: str | Path, output_path: str | Path) -> dict[str, Any]:
    """Write a deterministic, non-overwriting ZIP snapshot with a content digest."""
    root_arg = Path(graph_root).expanduser()
    if root_arg.is_symlink():
        raise SpaError("knowledge graph root must not be a symlink")
    root = root_arg.resolve(strict=True)
    graph, node_count = _validate_graph(root)
    root_fd = _open_root_fd(root)
    payloads: dict[str, bytes] = {}
    try:
        for node in graph.nodes.values():
            relative = node.path.relative_to(root).as_posix()
            if node.raw_markdown is None:
                raise SpaError(f"knowledge graph source text is unavailable: {relative}")
            payloads[_safe_member_path(relative)] = node.raw_markdown.encode("utf-8")
        for name in sorted(ROOT_DOCS):
            try:
                payloads[name] = _read_root_doc(root_fd, name)
            except FileNotFoundError:
                continue
    finally:
        os.close(root_fd)
    if len(payloads) > MAX_FILES:
        raise SpaError("knowledge graph has too many files to bundle")
    if any(len(content) > MAX_FILE_BYTES for content in payloads.values()):
        raise SpaError("a knowledge graph file is above the bundle size limit")
    if sum(map(len, payloads.values())) > MAX_TOTAL_BYTES:
        raise SpaError("knowledge graph is above the total bundle size limit")

    files = [
        {"path": name, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        for name, content in sorted(payloads.items())
    ]
    manifest = {
        "format": BUNDLE_FORMAT,
        "format_version": BUNDLE_VERSION,
        "node_count": node_count,
        "file_count": len(files),
        "files": files,
        "content_root_sha256": _content_root(files),
        "staged_content_included": False,
        "digest_scope": "integrity only; the digest does not identify or authenticate a publisher",
    }
    manifest_bytes = (
        json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8") + b"\n"
    )
    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
        raise SpaError("knowledge graph manifest is above the size limit")
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(
        archive_buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for name, content in sorted(payloads.items()):
            info = zipfile.ZipInfo(f"knowledge_graph/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            archive.writestr(info, content)
        info = zipfile.ZipInfo(MANIFEST_NAME, date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = (stat.S_IFREG | 0o600) << 16
        archive.writestr(info, manifest_bytes)
    blob = archive_buffer.getvalue()
    if len(blob) > MAX_ARCHIVE_BYTES:
        raise SpaError("knowledge graph archive is above the compressed size limit")
    output = Path(output_path).expanduser().absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    fd = -1
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as stream:
            fd = -1
            stream.write(blob)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError as exc:
        raise SpaError(f"bundle output already exists: {output}") from exc
    finally:
        if fd >= 0:
            os.close(fd)
    return {
        "path": str(output),
        "file_count": len(files),
        "node_count": node_count,
        "bundle_bytes": len(blob),
        "content_root_sha256": manifest["content_root_sha256"],
    }


def verify_knowledge_bundle(
    bundle_path: str | Path, *, include_files: bool = False
) -> dict[str, Any]:
    """Check archive structure, every file digest, and the KG schema without persistent extraction."""
    path = Path(bundle_path).expanduser()
    if path.is_symlink() or not path.is_file():
        raise SpaError("bundle path must be a regular file, not a symlink")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        source_stat = os.fstat(fd)
        if not stat.S_ISREG(source_stat.st_mode):
            raise SpaError("bundle path must be a regular file")
        if source_stat.st_size > MAX_ARCHIVE_BYTES:
            raise SpaError("bundle file is above the compressed size limit")
        with os.fdopen(os.dup(fd), "rb") as source:
            with zipfile.ZipFile(source, "r") as archive:
                infos = archive.infolist()
                names = [info.filename for info in infos]
                if len(names) != len(set(names)) or len(names) > MAX_FILES + 1:
                    raise SpaError("bundle has duplicate paths or too many files")
                if names.count(MANIFEST_NAME) != 1:
                    raise SpaError("bundle must contain one manifest.json")
                if sum(info.file_size for info in infos) > MAX_TOTAL_BYTES + MAX_MANIFEST_BYTES:
                    raise SpaError("bundle uncompressed size is above the limit")
                for info in infos:
                    if info.flag_bits & 0x1 or info.compress_type not in {
                        zipfile.ZIP_STORED,
                        zipfile.ZIP_DEFLATED,
                    }:
                        raise SpaError("bundle uses an unsupported ZIP feature")
                    if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
                        raise SpaError("bundle cannot contain directories or symbolic links")
                    if info.filename != MANIFEST_NAME:
                        prefix = "knowledge_graph/"
                        if not info.filename.startswith(prefix):
                            raise SpaError("bundle contains a path outside the knowledge graph")
                        _safe_member_path(info.filename.removeprefix(prefix))
                manifest_info = next(info for info in infos if info.filename == MANIFEST_NAME)
                if manifest_info.file_size > MAX_MANIFEST_BYTES:
                    raise SpaError("bundle manifest is above the size limit")
                manifest = json.loads(
                    archive.read(manifest_info).decode("utf-8"),
                    object_pairs_hook=_unique_json_object,
                )
                expected_keys = {
                    "format",
                    "format_version",
                    "node_count",
                    "file_count",
                    "files",
                    "content_root_sha256",
                    "staged_content_included",
                    "digest_scope",
                }
                if not isinstance(manifest, dict) or set(manifest) != expected_keys:
                    raise SpaError("bundle manifest fields are invalid")
                if (
                    manifest["format"] != BUNDLE_FORMAT
                    or type(manifest["format_version"]) is not int
                    or manifest["format_version"] != BUNDLE_VERSION
                ):
                    raise SpaError("unsupported knowledge bundle format")
                if (
                    manifest["staged_content_included"] is not False
                    or manifest["digest_scope"]
                    != "integrity only; the digest does not identify or authenticate a publisher"
                ):
                    raise SpaError("bundle must exclude staged content")
                entries = manifest["files"]
                if not isinstance(entries, list) or not entries or len(entries) > MAX_FILES:
                    raise SpaError("bundle file manifest is invalid")
                if type(manifest["node_count"]) is not int or manifest["node_count"] < 1:
                    raise SpaError("bundle node count is invalid")
                if type(manifest["file_count"]) is not int or manifest["file_count"] != len(
                    entries
                ):
                    raise SpaError("bundle file manifest order or count is invalid")
                if not all(isinstance(item, dict) for item in entries):
                    raise SpaError("bundle file manifest entry is invalid")
                if not all(isinstance(item.get("path"), str) for item in entries):
                    raise SpaError("bundle file path is invalid")
                if [item.get("path") for item in entries] != sorted(
                    item.get("path") for item in entries
                ):
                    raise SpaError("bundle file manifest order is invalid")
                if not isinstance(manifest["content_root_sha256"], str) or manifest[
                    "content_root_sha256"
                ] != _content_root(entries):
                    raise SpaError("bundle content root digest is invalid")
                expected_names = {MANIFEST_NAME}
                checked_payloads: dict[str, bytes] = {}
                for entry in entries:
                    if not isinstance(entry, dict) or set(entry) != {
                        "path",
                        "size_bytes",
                        "sha256",
                    }:
                        raise SpaError("bundle file entry is invalid")
                    relative = _safe_member_path(entry["path"])
                    if type(entry["size_bytes"]) is not int or entry["size_bytes"] < 0:
                        raise SpaError("bundle file size is invalid")
                    if not isinstance(entry["sha256"], str) or len(entry["sha256"]) != 64:
                        raise SpaError("bundle file hash is invalid")
                    if relative in checked_payloads:
                        raise SpaError("bundle file manifest has duplicate paths")
                    archive_name = f"knowledge_graph/{relative}"
                    expected_names.add(archive_name)
                    try:
                        info = archive.getinfo(archive_name)
                    except KeyError as exc:
                        raise SpaError(f"bundle is missing {archive_name}") from exc
                    if info.file_size != entry["size_bytes"] or info.file_size > MAX_FILE_BYTES:
                        raise SpaError(f"bundle size does not match manifest: {relative}")
                    payload = archive.read(info)
                    if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                        raise SpaError(f"bundle digest does not match: {relative}")
                    checked_payloads[relative] = payload
                if set(names) != expected_names:
                    raise SpaError("bundle contains files that are not listed in its manifest")
    except (
        zipfile.BadZipFile,
        UnicodeDecodeError,
        json.JSONDecodeError,
        OSError,
        KeyError,
        TypeError,
    ) as exc:
        if isinstance(exc, SpaError):
            raise
        raise SpaError(f"invalid knowledge bundle: {type(exc).__name__}") from exc
    finally:
        os.close(fd)

    with tempfile.TemporaryDirectory(prefix="spa-kg-bundle-verify-") as temporary:
        root = Path(temporary) / "knowledge_graph"
        for relative, payload in checked_payloads.items():
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
        _graph, node_count = _validate_graph(root)
        if node_count != manifest["node_count"]:
            raise SpaError("bundle node count does not match its manifest")
    result = {
        "status": "verified",
        "file_count": manifest["file_count"],
        "node_count": manifest["node_count"],
        "content_root_sha256": manifest["content_root_sha256"],
        "publisher_authenticated": False,
    }
    if include_files:
        result["files"] = [dict(entry) for entry in manifest["files"]]
    return result


def compare_knowledge_bundles(
    previous_path: str | Path, current_path: str | Path
) -> dict[str, Any]:
    """Verify two bundles and report file-level changes without exposing file contents."""
    previous = verify_knowledge_bundle(previous_path, include_files=True)
    current = verify_knowledge_bundle(current_path, include_files=True)
    previous_files = {entry["path"]: entry for entry in previous["files"]}
    current_files = {entry["path"]: entry for entry in current["files"]}

    added_paths = sorted(current_files.keys() - previous_files.keys())
    removed_paths = sorted(previous_files.keys() - current_files.keys())
    changed_paths = sorted(
        path
        for path in previous_files.keys() & current_files.keys()
        if previous_files[path]["sha256"] != current_files[path]["sha256"]
    )
    changes = [
        {
            "path": path,
            "change": "added",
            "new_sha256": current_files[path]["sha256"],
            "new_size_bytes": current_files[path]["size_bytes"],
        }
        for path in added_paths
    ]
    changes.extend(
        {
            "path": path,
            "change": "removed",
            "previous_sha256": previous_files[path]["sha256"],
            "previous_size_bytes": previous_files[path]["size_bytes"],
        }
        for path in removed_paths
    )
    changes.extend(
        {
            "path": path,
            "change": "modified",
            "previous_sha256": previous_files[path]["sha256"],
            "current_sha256": current_files[path]["sha256"],
            "previous_size_bytes": previous_files[path]["size_bytes"],
            "current_size_bytes": current_files[path]["size_bytes"],
        }
        for path in changed_paths
    )
    changes.sort(key=lambda item: (item["path"], item["change"]))
    return {
        "status": "unchanged" if not changes else "changed",
        "previous": {
            "file_count": previous["file_count"],
            "node_count": previous["node_count"],
            "content_root_sha256": previous["content_root_sha256"],
            "publisher_authenticated": False,
        },
        "current": {
            "file_count": current["file_count"],
            "node_count": current["node_count"],
            "content_root_sha256": current["content_root_sha256"],
            "publisher_authenticated": False,
        },
        "counts": {
            "added": len(added_paths),
            "removed": len(removed_paths),
            "modified": len(changed_paths),
        },
        "changes": changes,
        "file_contents_disclosed": False,
    }
