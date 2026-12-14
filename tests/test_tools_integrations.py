"""spa.integrations.archive (local + mocked S3) and spa.integrations.google (status only)."""

from __future__ import annotations

import datetime as dt
import hashlib
import io

import pytest

from spa.integrations import archive, google

DAY = dt.date(2026, 1, 10)


@pytest.fixture()
def report(tmp_path, monkeypatch):
    monkeypatch.setenv("SPA_HOME", str(tmp_path / "home"))
    path = tmp_path / "home" / "output" / "rca.md"
    path.parent.mkdir(parents=True)
    path.write_text("# RCA\n\nAll good.\n")
    return path


def test_local_archive_copies_and_verifies(report, tmp_path, monkeypatch):
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(tmp_path / "arch"))
    res = archive.archive_output(report, "rca", today=DAY)
    assert res.backend == "local" and res.bytes == report.stat().st_size
    assert res.location.endswith("arch/rca/2026-01-10/rca.md")
    with pytest.raises(archive.ArchiveError, match="already exists"):
        archive.archive_output(report, "rca", today=DAY)
    assert archive.archive_output(report, "rca", today=DAY, overwrite=True).sha256 == res.sha256


def test_archive_rejects_bad_kind_and_missing_file(report, tmp_path):
    with pytest.raises(archive.ArchiveError, match="slug"):
        archive.archive_key("../etc", report)
    with pytest.raises(archive.ArchiveError, match="not a file"):
        archive.archive_output(tmp_path / "nope.md", "rca")
    with pytest.raises(archive.ArchiveError, match="unknown archive backend"):
        archive.get_backend("ftp")


class ClientError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


class CloseFailingBody(io.BytesIO):
    def close(self):
        already_closed = self.closed
        super().close()
        if not already_closed:
            raise OSError("fake close failure")


class FakeS3:
    def __init__(self, size_override=None, uploaded_override=None, close_error=False):
        self.objects, self.size_override = {}, size_override
        self.uploaded_override = uploaded_override
        self.close_error = close_error

    def head_object(self, Bucket, Key):  # noqa: N803 - boto3 keyword names
        if (Bucket, Key) not in self.objects:
            raise ClientError("404")
        return {"ContentLength": self.size_override or len(self.objects[(Bucket, Key)])}

    def get_object(self, Bucket, Key):  # noqa: N803
        if (Bucket, Key) not in self.objects:
            raise ClientError("404")
        body = self.objects[(Bucket, Key)]
        stream = CloseFailingBody(body) if self.close_error else io.BytesIO(body)
        return {"Body": stream}

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None):  # noqa: N803
        if IfNoneMatch == "*" and (Bucket, Key) in self.objects:
            raise ClientError("PreconditionFailed")
        uploaded = Body.read()
        if self.uploaded_override is not None:
            uploaded = self.uploaded_override
        self.objects[(Bucket, Key)] = uploaded


def test_s3_archive_with_mock_client(report):
    s3 = FakeS3()
    backend = archive.S3Backend(bucket="example-bucket", prefix="agent", client=s3)
    res = archive.archive_output(report, "rca", backend=backend, today=DAY)
    assert res.location == "s3://example-bucket/agent/rca/2026-01-10/rca.md"
    assert (
        res.sha256
        == hashlib.sha256(s3.objects[("example-bucket", "agent/rca/2026-01-10/rca.md")]).hexdigest()
    )
    with pytest.raises(archive.ArchiveError, match="exists"):
        archive.archive_output(report, "rca", backend=backend, today=DAY)


def test_s3_size_mismatch_fails_verification(report):
    backend = archive.S3Backend(bucket="b", prefix="", client=FakeS3(size_override=1))
    with pytest.raises(archive.ArchiveError, match="verification failed"):
        archive.archive_output(report, "rca", backend=backend, today=DAY)


def test_s3_same_size_uploaded_byte_mutation_fails_checksum_verification(report):
    original = report.read_bytes()
    mutated = bytes([original[0] ^ 1]) + original[1:]
    assert len(mutated) == len(original)
    backend = archive.S3Backend(bucket="b", client=FakeS3(uploaded_override=mutated))

    with pytest.raises(archive.ArchiveError, match="checksum differs"):
        archive.archive_output(report, "rca", backend=backend, today=DAY)


def test_s3_readback_close_error_is_wrapped_as_archive_error(report):
    backend = archive.S3Backend(bucket="b", client=FakeS3(close_error=True))

    with pytest.raises(archive.ArchiveError, match="cannot verify archived object"):
        archive.archive_output(report, "rca", backend=backend, today=DAY)


def test_s3_needs_bucket_and_surfaces_auth_errors(report, monkeypatch):
    monkeypatch.delenv("SPA_ARCHIVE_BUCKET", raising=False)
    with pytest.raises(archive.ArchiveError, match="SPA_ARCHIVE_BUCKET"):
        archive.S3Backend(client=FakeS3())

    class Expired(FakeS3):
        def put_object(self, **kw):
            raise ClientError("ExpiredToken")

    backend = archive.S3Backend(bucket="b", client=Expired())
    with pytest.raises(archive.ArchiveError, match="credentials"):
        archive.archive_output(report, "rca", backend=backend)


def test_s3_upload_and_verification_errors_do_not_echo_exception_contents(report):
    secret = "synthetic-aws-private-value"

    class LeakingUpload(FakeS3):
        def put_object(self, **kw):
            raise RuntimeError(f"request failed with credential={secret}")

    upload = archive.S3Backend(bucket="b", client=LeakingUpload())
    with pytest.raises(archive.ArchiveError) as upload_error:
        archive.archive_output(report, "rca", backend=upload, today=DAY)
    assert secret not in str(upload_error.value)
    assert "RuntimeError" in str(upload_error.value)
    assert upload_error.value.__suppress_context__

    class LeakingVerification(FakeS3):
        def head_object(self, **kw):
            raise RuntimeError(f"request failed with credential={secret}")

    verification = archive.S3Backend(bucket="b", client=LeakingVerification())
    with pytest.raises(archive.ArchiveError) as verification_error:
        archive.archive_output(report, "rca", backend=verification, today=DAY)
    assert secret not in str(verification_error.value)
    assert "RuntimeError" in str(verification_error.value)
    assert verification_error.value.__suppress_context__


def test_archive_cli(report, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(tmp_path / "arch"))
    assert archive.main([str(report), "--kind", "adhoc"]) == 0
    assert "archived to" in capsys.readouterr().out
    assert archive.main([str(report), "--kind", "Bad Kind"]) == 1


def test_local_archive_refuses_planted_symlink(report, tmp_path, monkeypatch):
    arch = tmp_path / "arch"
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(arch))
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    dest = arch / "rca" / DAY.isoformat() / "rca.md"
    dest.parent.mkdir(parents=True)
    dest.symlink_to(victim)  # dangling-or-not, it must never be written through
    with pytest.raises(archive.ArchiveError, match="already exists"):
        archive.archive_output(report, "rca", today=DAY)
    assert victim.read_text() == "keep me"
    archive.archive_output(report, "rca", today=DAY, overwrite=True)
    assert victim.read_text() == "keep me" and not dest.is_symlink()
    dangling = arch / "rca" / "2026-01-11" / "rca.md"
    dangling.parent.mkdir(parents=True)
    dangling.symlink_to(tmp_path / "created-through-link.txt")
    with pytest.raises(archive.ArchiveError):
        archive.archive_output(report, "rca", today=dt.date(2026, 1, 11))
    assert not (tmp_path / "created-through-link.txt").exists()


def test_local_archive_does_not_follow_source_symlink_swapped_after_validation(
    report, tmp_path, monkeypatch
):
    arch = tmp_path / "arch"
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(arch))
    victim = tmp_path / "private.txt"
    victim.write_text("private data")
    open_source = archive._open_source_beneath
    swapped = False

    def swap_source_before_descriptor_walk(root, path):
        nonlocal swapped
        if path == report and not swapped:
            report.unlink()
            report.symlink_to(victim)
            swapped = True
        return open_source(root, path)

    monkeypatch.setattr(archive, "_open_source_beneath", swap_source_before_descriptor_walk)
    with pytest.raises(archive.ArchiveError, match="not a regular file"):
        archive.archive_output(report, "rca", today=DAY)

    assert swapped
    assert victim.read_text() == "private data"
    assert not (arch / "rca" / DAY.isoformat() / "rca.md").exists()


def test_local_archive_rejects_parent_symlink_swapped_after_validation(
    report, tmp_path, monkeypatch
):
    arch = tmp_path / "arch"
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(arch))
    parent = report.parent / "nested"
    parent.mkdir()
    nested_report = parent / "report.md"
    nested_report.write_text("approved output")
    outside = tmp_path / "outside"
    outside.mkdir()
    private = outside / "report.md"
    private.write_text("private data")
    moved_parent = tmp_path / "original-nested"
    open_source = archive._open_source_beneath

    def swap_parent_before_descriptor_walk(root, src):
        parent.rename(moved_parent)
        parent.symlink_to(outside, target_is_directory=True)
        return open_source(root, src)

    monkeypatch.setattr(archive, "_open_source_beneath", swap_parent_before_descriptor_walk)
    with pytest.raises(archive.ArchiveError, match="not a regular file"):
        archive.archive_output(nested_report, "rca", today=DAY)

    assert private.read_text() == "private data"
    assert not (arch / "rca" / DAY.isoformat() / "report.md").exists()


def test_local_archive_closes_source_fd_when_destination_open_fails(report, tmp_path, monkeypatch):
    arch = tmp_path / "arch"
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(arch))
    original_open = archive.os.open
    source_fds = []

    def fail_destination_open(path, flags, *args, **kwargs):
        if kwargs.get("dir_fd") is not None and flags & archive.os.O_CREAT:
            raise PermissionError("synthetic destination-open failure")
        if kwargs.get("dir_fd") is not None and not flags & archive.os.O_DIRECTORY:
            fd = original_open(path, flags, *args, **kwargs)
            source_fds.append(fd)
            return fd
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(archive.os, "open", fail_destination_open)
    with pytest.raises(PermissionError, match="destination-open failure"):
        archive.archive_output(report, "rca", today=DAY)

    assert len(source_fds) == 1
    with pytest.raises(OSError):
        archive.os.fstat(source_fds[0])


@pytest.mark.parametrize("overwrite", [False, True])
def test_local_archive_destination_parent_swap_cannot_redirect_write(
    report, tmp_path, monkeypatch, overwrite
):
    arch = tmp_path / "arch"
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(arch))
    private_dir = tmp_path / "outside"
    private_dir.mkdir()
    private = private_dir / report.name
    private.write_text("private data")
    if overwrite:
        archive.archive_output(report, "rca", today=DAY)

    destination_parent = arch / "rca" / DAY.isoformat()
    moved_parent = tmp_path / "moved-archive-parent"
    target_name = f".{report.name}.partial" if overwrite else report.name
    original_open = archive.os.open
    swapped = False

    def swap_parent_before_destination_open(path, flags, *args, **kwargs):
        nonlocal swapped
        if (
            kwargs.get("dir_fd") is not None
            and flags & archive.os.O_CREAT
            and path == target_name
            and not swapped
        ):
            destination_parent.rename(moved_parent)
            destination_parent.symlink_to(private_dir, target_is_directory=True)
            swapped = True
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(archive.os, "open", swap_parent_before_destination_open)
    with pytest.raises(archive.ArchiveError, match="without following symlinks"):
        archive.archive_output(report, "rca", today=DAY, overwrite=overwrite)

    assert swapped
    assert private.read_text() == "private data"
    assert (moved_parent / report.name).read_text() == report.read_text()
    assert not (moved_parent / f".{report.name}.partial").exists()


def test_archive_only_takes_regular_files_from_the_output_dir(report, tmp_path, monkeypatch):
    monkeypatch.setenv("SPA_ARCHIVE_DIR", str(tmp_path / "arch"))
    secret = tmp_path / "id_rsa"
    secret.write_text("not for archiving")
    with pytest.raises(archive.ArchiveError, match="outside"):
        archive.archive_output(secret, "adhoc", today=DAY)
    link = report.parent / "link.md"
    link.symlink_to(secret)
    with pytest.raises(archive.ArchiveError, match="not a file"):
        archive.archive_output(link, "adhoc", today=DAY)
    sneaky = report.parent / ".." / ".." / "id_rsa"
    with pytest.raises(archive.ArchiveError, match="outside"):
        archive.archive_output(sneaky, "adhoc", today=DAY)


def test_s3_upload_is_conditional_on_the_key_not_existing(report):
    s3 = FakeS3()
    backend = archive.S3Backend(bucket="b", prefix="p", client=s3)
    archive.archive_output(report, "rca", backend=backend, today=DAY)
    s3.objects[("b", "p/rca/2026-01-10/rca.md")] = 999  # someone else wrote it meanwhile
    with pytest.raises(archive.ArchiveError, match="exists"):
        backend.store(report, "rca/2026-01-10/rca.md", overwrite=False)
    assert s3.objects[("b", "p/rca/2026-01-10/rca.md")] == 999


def test_google_status_never_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("SPA_GOOGLE_TOKEN", str(tmp_path / "token.json"))
    monkeypatch.delenv("SPA_GOOGLE_CLIENT_SECRETS", raising=False)
    status = google.status()
    assert status["token"] is False and status["client_secrets"] is False
    assert google.token_path() == tmp_path / "token.json"


def test_google_without_libraries_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(google, "libraries_available", lambda: False)
    with pytest.raises(google.GoogleNotConfigured, match="pip install"):
        google.load_credentials()


def test_google_cli_status(capsys):
    assert google.main(["status"]) == 0
    assert "libraries" in capsys.readouterr().out


def test_google_scopes_are_limited_to_app_created_files():
    assert google.DEFAULT_SCOPES == ("https://www.googleapis.com/auth/drive.file",)


def test_google_token_is_created_private(tmp_path):
    import os
    import stat

    path = tmp_path / "google" / "token.json"
    old = os.umask(0)
    try:
        google.write_token(path, '{"token": "x"}')
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        path.chmod(0o644)
        google.write_token(path, '{"token": "y"}')  # replacing also resets the mode
    finally:
        os.umask(old)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text() == '{"token": "y"}'
    assert [p.name for p in path.parent.iterdir()] == ["token.json"]
