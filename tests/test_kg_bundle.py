from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from spa.cli import main
from spa.errors import SpaError
from spa.kg.bundle import (
    compare_knowledge_bundles,
    pack_knowledge_graph,
    verify_knowledge_bundle,
)
from spa.kg.index import write_index


def _packed_graph(mini_kg: Path, tmp_path: Path) -> Path:
    write_index(mini_kg)
    output = tmp_path / "knowledge.spakg"
    pack_knowledge_graph(mini_kg, output)
    return output


def test_bundle_is_byte_reproducible_and_excludes_staged_content(
    mini_kg: Path, tmp_path: Path
) -> None:
    staged = mini_kg / "_staged" / "finding.md"
    staged.parent.mkdir()
    staged.write_text("private unapproved draft", encoding="utf-8")
    write_index(mini_kg)
    first, second = tmp_path / "one.spakg", tmp_path / "two.spakg"
    first_result = pack_knowledge_graph(mini_kg, first)
    second_result = pack_knowledge_graph(mini_kg, second)
    assert first.read_bytes() == second.read_bytes()
    assert first_result["content_root_sha256"] == second_result["content_root_sha256"]
    with zipfile.ZipFile(first) as archive:
        names = archive.namelist()
        assert not any("_staged" in name for name in names)
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["staged_content_included"] is False
    assert manifest["node_count"] == 2


def test_bundle_verifies_content_and_graph_schema(mini_kg: Path, tmp_path: Path) -> None:
    result = verify_knowledge_bundle(_packed_graph(mini_kg, tmp_path))
    assert result["status"] == "verified"
    assert result["node_count"] == 2
    assert result["publisher_authenticated"] is False
    assert "files" not in result


def test_bundle_compare_reports_added_and_modified_files_without_contents(
    mini_kg: Path, tmp_path: Path
) -> None:
    (mini_kg / "README.md").write_text("Original bundle notes.\n", encoding="utf-8")
    previous = _packed_graph(mini_kg, tmp_path)
    (mini_kg / "README.md").write_text("Updated bundle notes.\n", encoding="utf-8")
    (mini_kg / "TARGETS.md").write_text("Reviewed deployment targets.\n", encoding="utf-8")
    current = tmp_path / "current.spakg"
    pack_knowledge_graph(mini_kg, current)

    report = compare_knowledge_bundles(previous, current)

    assert report["status"] == "changed"
    assert report["counts"] == {"added": 1, "removed": 0, "modified": 1}
    assert [(item["path"], item["change"]) for item in report["changes"]] == [
        ("README.md", "modified"),
        ("TARGETS.md", "added"),
    ]
    assert report["file_contents_disclosed"] is False
    assert "Updated bundle notes." not in json.dumps(report)
    assert report["previous"]["content_root_sha256"] != report["current"]["content_root_sha256"]


def test_bundle_compare_reports_unchanged_snapshots(mini_kg: Path, tmp_path: Path) -> None:
    bundle = _packed_graph(mini_kg, tmp_path)

    report = compare_knowledge_bundles(bundle, bundle)

    assert report["status"] == "unchanged"
    assert report["counts"] == {"added": 0, "removed": 0, "modified": 0}
    assert report["changes"] == []


def test_bundle_compare_reports_removed_files(mini_kg: Path, tmp_path: Path) -> None:
    (mini_kg / "TARGETS.md").write_text("Old deployment target.\n", encoding="utf-8")
    previous = _packed_graph(mini_kg, tmp_path)
    (mini_kg / "TARGETS.md").unlink()
    current = tmp_path / "current.spakg"
    pack_knowledge_graph(mini_kg, current)

    report = compare_knowledge_bundles(previous, current)

    assert report["counts"] == {"added": 0, "removed": 1, "modified": 0}
    assert report["changes"][0]["path"] == "TARGETS.md"
    assert report["changes"][0]["change"] == "removed"


def test_bundle_pack_never_overwrites_an_existing_path(mini_kg: Path, tmp_path: Path) -> None:
    output = _packed_graph(mini_kg, tmp_path)
    original = output.read_bytes()
    with pytest.raises(SpaError, match="already exists"):
        pack_knowledge_graph(mini_kg, output)
    assert output.read_bytes() == original


def test_bundle_rejects_symlink_output(mini_kg: Path, tmp_path: Path) -> None:
    target = tmp_path / "real.spakg"
    target.write_bytes(b"protected")
    link = tmp_path / "link.spakg"
    link.symlink_to(target)
    with pytest.raises(SpaError, match="already exists"):
        pack_knowledge_graph(mini_kg, link)
    assert target.read_bytes() == b"protected"


def test_bundle_verification_rejects_tampered_file(mini_kg: Path, tmp_path: Path) -> None:
    original = _packed_graph(mini_kg, tmp_path)
    tampered = tmp_path / "tampered.spakg"
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(tampered, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename.endswith("core/tables/events.md"):
                data = data.replace(b"Events.", b"Xvents.", 1)
            target.writestr(info, data)
    with pytest.raises(SpaError, match="digest does not match"):
        verify_knowledge_bundle(tampered)


def test_bundle_verification_rejects_duplicate_zip_paths(mini_kg: Path, tmp_path: Path) -> None:
    original = _packed_graph(mini_kg, tmp_path)
    duplicated = tmp_path / "duplicate-path.spakg"
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(duplicated, "w") as target:
        for info in source.infolist():
            target.writestr(info, source.read(info.filename))
        with pytest.warns(UserWarning, match="Duplicate name"):
            target.writestr("manifest.json", source.read("manifest.json"))

    with pytest.raises(SpaError, match="duplicate paths"):
        verify_knowledge_bundle(duplicated)


def test_bundle_verification_rejects_duplicate_manifest_json_keys(
    mini_kg: Path, tmp_path: Path
) -> None:
    original = _packed_graph(mini_kg, tmp_path)
    duplicated = tmp_path / "duplicate-manifest-key.spakg"
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(duplicated, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "manifest.json":
                text = data.decode("utf-8")
                text = text.replace(
                    '"format_version": 1,', '"format_version": 1, "format_version": 1,', 1
                )
                data = text.encode("utf-8")
            target.writestr(info, data)

    with pytest.raises(SpaError, match="duplicate JSON key: format_version"):
        verify_knowledge_bundle(duplicated)


def test_bundle_verification_rejects_path_traversal(mini_kg: Path, tmp_path: Path) -> None:
    original = _packed_graph(mini_kg, tmp_path)
    malicious = tmp_path / "traversal.spakg"
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(malicious, "w") as target:
        for info in source.infolist():
            target.writestr(info, source.read(info.filename))
        target.writestr("knowledge_graph/../../outside.md", "not extracted")
    with pytest.raises(SpaError, match="unsafe path"):
        verify_knowledge_bundle(malicious)


def test_bundle_verification_rejects_symlink_input(mini_kg: Path, tmp_path: Path) -> None:
    target = _packed_graph(mini_kg, tmp_path)
    link = tmp_path / "link.spakg"
    link.symlink_to(target)
    with pytest.raises(SpaError, match="symlink"):
        verify_knowledge_bundle(link)


def test_bundle_cli_pack_and_verify(mini_kg: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    import spa.paths

    write_index(mini_kg)
    monkeypatch.setattr(spa.paths, "KG_ROOT", mini_kg)
    bundle = tmp_path / "cli.spakg"
    assert main(["kg", "pack", "--out", str(bundle)]) == 0
    assert json.loads(capsys.readouterr().out)["node_count"] == 2
    assert main(["kg", "verify", str(bundle)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "verified"
    assert main(["kg", "compare", str(bundle), str(bundle)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "unchanged"
    assert report["file_contents_disclosed"] is False


def test_bundle_refuses_a_stale_graph_index(mini_kg: Path, tmp_path: Path) -> None:
    write_index(mini_kg)
    node = mini_kg / "core" / "metrics" / "event_count.md"
    node.write_text(
        node.read_text(encoding="utf-8").replace("title: Event count", "title: Changed count"),
        encoding="utf-8",
    )
    with pytest.raises(SpaError, match="index is stale"):
        pack_knowledge_graph(mini_kg, tmp_path / "stale.spakg")
