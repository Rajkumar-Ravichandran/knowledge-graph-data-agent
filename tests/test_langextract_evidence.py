from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from spa import evidence
from spa.cli import main
from spa.errors import SpaError
from spa.evidence import verify_langextract_jsonl


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    return path


def _document(text: str, extractions: list[dict], document_id: str = "demo") -> dict:
    return {"document_id": document_id, "text": text, "extractions": extractions}


def _extraction(value: str, start: int, end: int, extraction_class: str = "fact") -> dict:
    return {
        "extraction_class": extraction_class,
        "extraction_text": value,
        "char_interval": {"start_pos": start, "end_pos": end},
    }


def test_verifies_exact_unicode_spans_in_multiple_documents(tmp_path: Path) -> None:
    path = _write_jsonl(
        tmp_path / "extract.jsonl",
        [
            _document("Café costs $5.", [_extraction("Café", 0, 4)]),
            _document("Rate is 12%.", [_extraction("12%", 8, 11)], "second"),
        ],
    )

    report = verify_langextract_jsonl(path)

    assert report.ok
    assert (report.documents, report.extractions, report.grounded, report.ungrounded) == (
        2,
        2,
        2,
        0,
    )


@pytest.mark.parametrize(
    ("interval", "value", "code"),
    [
        ({"start_pos": 0, "end_pos": 4}, "nope", "text_mismatch"),
        ({"start_pos": -1, "end_pos": 4}, "Café", "invalid_offsets"),
        ({"start_pos": 0, "end_pos": 99}, "Café", "invalid_offsets"),
        ({"start_pos": True, "end_pos": 4}, "Café", "invalid_offsets"),
    ],
)
def test_reports_span_integrity_errors_without_printing_source(
    tmp_path: Path, interval: dict, value: str, code: str
) -> None:
    path = _write_jsonl(
        tmp_path / "extract.jsonl",
        [
            _document(
                "private source phrase",
                [
                    {
                        "extraction_class": "fact",
                        "extraction_text": value,
                        "char_interval": interval,
                    }
                ],
            )
        ],
    )

    report = verify_langextract_jsonl(path)

    assert not report.ok
    assert report.findings[0].code == code
    assert report.grounded == 0
    assert "private source phrase" not in json.dumps(report.to_dict())


def test_null_interval_is_counted_and_can_be_required_by_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_jsonl(
        tmp_path / "extract.jsonl",
        [
            _document(
                "Some source.",
                [
                    {
                        "extraction_class": "fact",
                        "extraction_text": "not found",
                        "char_interval": None,
                    }
                ],
            )
        ],
    )

    assert verify_langextract_jsonl(path).ungrounded == 1
    assert main(["evidence", "verify-langextract", str(path)]) == 0
    assert main(["evidence", "verify-langextract", str(path), "--require-all-grounded"]) == 1
    assert "1 ungrounded" in capsys.readouterr().out


def test_rejects_missing_fields_malformed_json_and_empty_file(tmp_path: Path) -> None:
    missing = _write_jsonl(
        tmp_path / "missing.jsonl",
        [_document("Text", [{"extraction_class": "fact", "extraction_text": "Text"}])],
    )
    assert verify_langextract_jsonl(missing).findings[0].code == "missing_char_interval"

    malformed = tmp_path / "malformed.jsonl"
    malformed.write_text("{bad json}\n", encoding="utf-8")
    with pytest.raises(SpaError, match="invalid JSON on line 1"):
        verify_langextract_jsonl(malformed)

    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(SpaError, match="no annotated documents"):
        verify_langextract_jsonl(empty)


def test_rejects_langextract_input_over_total_size_limit(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "oversized.jsonl"
    path.write_bytes(b" " * 17)
    monkeypatch.setattr(evidence, "MAX_LANGEXTRACT_JSONL_BYTES", 16)
    monkeypatch.setattr(evidence, "MAX_LANGEXTRACT_RECORD_BYTES", 32)

    with pytest.raises(SpaError, match="exceeds 16 bytes"):
        verify_langextract_jsonl(path)


def test_rejects_langextract_record_over_size_limit(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "oversized-record.jsonl"
    path.write_bytes(b" " * 17 + b"\n")
    monkeypatch.setattr(evidence, "MAX_LANGEXTRACT_JSONL_BYTES", 32)
    monkeypatch.setattr(evidence, "MAX_LANGEXTRACT_RECORD_BYTES", 16)

    with pytest.raises(SpaError, match="record on line 1 exceeds 16 bytes"):
        verify_langextract_jsonl(path)


@pytest.mark.skipif(os.name != "posix", reason="symlink behavior is POSIX-specific")
def test_rejects_symlinked_langextract_jsonl_path(tmp_path: Path) -> None:
    target = _write_jsonl(
        tmp_path / "target.jsonl", [_document("text", [_extraction("text", 0, 4)])]
    )
    link = tmp_path / "linked.jsonl"
    link.symlink_to(target)

    with pytest.raises(SpaError, match="regular file"):
        verify_langextract_jsonl(link)


def test_cli_json_report_is_machine_readable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_jsonl(
        tmp_path / "extract.jsonl",
        [_document("Source fact.", [_extraction("fact", 7, 11)])],
    )

    assert main(["evidence", "verify-langextract", str(path), "--json"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is True
    assert output["grounded"] == 1
