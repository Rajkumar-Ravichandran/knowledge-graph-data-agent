from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from spa import evidence
from spa.cli import main
from spa.errors import SpaError
from spa.evidence import verify_mineru_middle_json


def _document() -> dict:
    return {
        "metadata": {
            "file_suffix": "pdf",
            "producer": {"name": "mineru", "version": "4.5.6"},
        },
        "extensions": {"mineru": {"tier": "flash", "parse_mode": "ocr"}},
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {
                        "type": "text",
                        "index": 0,
                        "content": [{"type": "text", "content": "private source"}],
                    },
                    {"type": "table", "index": 1, "content": []},
                ],
            },
            {"page_idx": 2, "blocks": [{"type": "text", "index": 0, "content": []}]},
        ],
        "is_full_document": True,
        "schema": "docvortex.middle",
        "schema_version": "2.1",
    }


def _write(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_validates_page_and_block_provenance_without_copying_content(tmp_path: Path) -> None:
    path = _write(tmp_path / "middle.json", _document())

    report = verify_mineru_middle_json(path, require_full_document=True)

    assert report.ok
    assert (report.pages, report.blocks) == (2, 3)
    assert report.file_suffix == "pdf"
    assert report.producer_version == "4.5.6"
    assert (report.tier, report.parse_mode) == ("flash", "ocr")
    assert "private source" not in json.dumps(report.to_dict())


def test_missing_parse_provenance_is_reported_as_unavailable_not_an_error(tmp_path: Path) -> None:
    payload = _document()
    payload.pop("extensions")
    payload["metadata"].pop("file_suffix")

    report = verify_mineru_middle_json(_write(tmp_path / "middle.json", payload))

    assert report.ok
    assert (report.file_suffix, report.tier, report.parse_mode) == (None, None, None)


def test_unprintable_or_oversized_provenance_is_omitted(tmp_path: Path) -> None:
    payload = _document()
    payload["extensions"]["mineru"]["parse_mode"] = "ocr\n\x1b[31m"
    payload["metadata"]["producer"]["version"] = "v" * 129

    report = verify_mineru_middle_json(_write(tmp_path / "middle.json", payload))

    assert report.ok
    assert report.producer_version is None
    assert report.parse_mode is None


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda page: page.update(page_idx=True), "invalid_page_index"),
        (lambda page: page.update(blocks={}), "invalid_blocks"),
        (lambda page: page["blocks"][0].update(index=False), "invalid_block_index"),
        (lambda page: page["blocks"][0].update(type=""), "invalid_block_type"),
    ],
)
def test_reports_invalid_provenance_fields(tmp_path: Path, mutate, code: str) -> None:
    payload = _document()
    mutate(payload["pages"][0])

    report = verify_mineru_middle_json(_write(tmp_path / "middle.json", payload))

    assert not report.ok
    assert code in {finding.code for finding in report.findings}


def test_reports_duplicate_page_and_block_indices(tmp_path: Path) -> None:
    payload = _document()
    payload["pages"][0]["blocks"].append({"type": "text", "index": 1})
    payload["pages"].append({"page_idx": 0, "blocks": [{"type": "text", "index": 0}]})

    report = verify_mineru_middle_json(_write(tmp_path / "middle.json", payload))

    assert {finding.code for finding in report.findings} == {
        "duplicate_page_index",
        "duplicate_block_index",
    }


def test_partial_parse_is_valid_unless_full_document_is_required(tmp_path: Path) -> None:
    payload = _document()
    payload["is_full_document"] = False
    path = _write(tmp_path / "middle.json", payload)

    assert verify_mineru_middle_json(path).ok
    required = verify_mineru_middle_json(path, require_full_document=True)
    assert not required.ok
    assert required.full_document is False


def test_rejects_unsupported_schema_and_empty_pages(tmp_path: Path) -> None:
    payload = _document()
    payload["schema_version"] = "2.2"
    with pytest.raises(SpaError, match="unsupported MinerU schema"):
        verify_mineru_middle_json(_write(tmp_path / "unsupported.json", payload))

    payload = _document()
    payload["pages"] = []
    with pytest.raises(SpaError, match="non-empty pages"):
        verify_mineru_middle_json(_write(tmp_path / "empty.json", payload))


def test_rejects_mineru_json_over_size_limit(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "oversized.json"
    path.write_bytes(b" " * 17)
    monkeypatch.setattr(evidence, "MAX_MINERU_JSON_BYTES", 16)

    with pytest.raises(SpaError, match="exceeds 16 bytes"):
        verify_mineru_middle_json(path)


@pytest.mark.skipif(os.name != "posix", reason="symlink behavior is POSIX-specific")
def test_rejects_symlinked_mineru_json_path(tmp_path: Path) -> None:
    target = _write(tmp_path / "target.json", _document())
    link = tmp_path / "linked.json"
    link.symlink_to(target)

    with pytest.raises(SpaError, match="regular file"):
        verify_mineru_middle_json(link)


def test_cli_reports_partial_document_and_can_fail_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = _document()
    payload["is_full_document"] = False
    path = str(_write(tmp_path / "middle.json", payload))

    assert main(["evidence", "verify-mineru", path]) == 0
    output = capsys.readouterr().out
    assert "full document: False" in output
    assert "source: pdf" in output
    assert "producer: 4.5.6" in output
    assert "tier: flash" in output
    assert "parse mode: ocr" in output
    assert main(["evidence", "verify-mineru", path, "--require-full-document", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["full_document_required"] is True
    assert report["ok"] is False
    assert report["tier"] == "flash"
    assert report["parse_mode"] == "ocr"
