"""Validate local extraction evidence and document-parser provenance."""

from __future__ import annotations

import json
import os
import stat
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from spa.errors import SpaError

MAX_MINERU_JSON_BYTES = 100 * 1024 * 1024
MAX_LANGEXTRACT_JSONL_BYTES = 100 * 1024 * 1024
MAX_LANGEXTRACT_RECORD_BYTES = 25 * 1024 * 1024
MAX_MINERU_PROVENANCE_LENGTH = 128


@dataclass(frozen=True)
class SpanFinding:
    """A safe-to-print validation finding; source text is never included."""

    line: int
    document_id: str | None
    extraction: int
    code: str
    extraction_class: str | None = None
    start: int | None = None
    end: int | None = None


@dataclass(frozen=True)
class LangExtractReport:
    """Counts and findings for one LangExtract annotated-document JSONL file."""

    documents: int
    extractions: int
    grounded: int
    ungrounded: int
    findings: tuple[SpanFinding, ...]

    @property
    def ok(self) -> bool:
        return not self.findings

    def to_dict(self) -> dict[str, Any]:
        return {
            "documents": self.documents,
            "extractions": self.extractions,
            "grounded": self.grounded,
            "ungrounded": self.ungrounded,
            "ok": self.ok,
            "findings": [asdict(finding) for finding in self.findings],
        }


@dataclass(frozen=True)
class MinerUFinding:
    """A safe-to-print MinerU structure finding; block content is never included."""

    code: str
    page_idx: int | None = None
    block_index: int | None = None


@dataclass(frozen=True)
class MinerUReport:
    """Structural and completeness checks for MinerU Middle JSON 2.1."""

    schema: str
    schema_version: str
    file_suffix: str | None
    producer_version: str | None
    tier: str | None
    parse_mode: str | None
    full_document: bool | None
    pages: int
    blocks: int
    findings: tuple[MinerUFinding, ...]
    full_document_required: bool = False

    @property
    def ok(self) -> bool:
        return not self.findings and (not self.full_document_required or self.full_document is True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "schema_version": self.schema_version,
            "file_suffix": self.file_suffix,
            "producer_version": self.producer_version,
            "tier": self.tier,
            "parse_mode": self.parse_mode,
            "full_document": self.full_document,
            "full_document_required": self.full_document_required,
            "pages": self.pages,
            "blocks": self.blocks,
            "ok": self.ok,
            "findings": [asdict(finding) for finding in self.findings],
        }


def _safe_provenance_string(value: Any) -> str | None:
    """Return bounded printable metadata without terminal control characters."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > MAX_MINERU_PROVENANCE_LENGTH or not value.isprintable():
        return None
    return value


def verify_mineru_middle_json(
    path: str | Path, *, require_full_document: bool = False
) -> MinerUReport:
    """Check page and block identity in a local MinerU Middle JSON 2.1 file.

    Reports include indices and counts only. Document text, tables, image references, and
    other content are never copied to findings or printed by this validator.
    """
    source = Path(path)
    try:
        discovered = source.lstat()
        if not stat.S_ISREG(discovered.st_mode):
            raise SpaError("MinerU Middle JSON path must be a regular file")
        descriptor = os.open(
            source,
            os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or (
                opened.st_dev,
                opened.st_ino,
            ) != (discovered.st_dev, discovered.st_ino):
                raise SpaError("MinerU Middle JSON file changed while it was opened")
            if opened.st_size > MAX_MINERU_JSON_BYTES:
                raise SpaError(f"MinerU Middle JSON exceeds {MAX_MINERU_JSON_BYTES} bytes")
            raw = stream.read(MAX_MINERU_JSON_BYTES + 1)
        if len(raw) > MAX_MINERU_JSON_BYTES:
            raise SpaError(f"MinerU Middle JSON exceeds {MAX_MINERU_JSON_BYTES} bytes")
        payload = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        reason = exc.msg if isinstance(exc, json.JSONDecodeError) else "invalid UTF-8"
        raise SpaError(f"invalid MinerU JSON in {source}: {reason}") from exc
    except OSError as exc:
        raise SpaError(f"cannot safely read MinerU Middle JSON file {source}: {exc}") from exc
    if not isinstance(payload, dict):
        raise SpaError(f"MinerU JSON in {source} must be an object")
    schema = payload.get("schema")
    version = payload.get("schema_version")
    if schema != "docvortex.middle" or version != "2.1":
        raise SpaError("unsupported MinerU schema; expected docvortex.middle version 2.1")
    pages = payload.get("pages")
    if not isinstance(pages, list) or not pages:
        raise SpaError("MinerU Middle JSON needs a non-empty pages array")

    findings: list[MinerUFinding] = []
    seen_pages: set[int] = set()
    page_count = block_count = 0
    for page in pages:
        if not isinstance(page, dict):
            findings.append(MinerUFinding("invalid_page"))
            continue
        page_idx = page.get("page_idx")
        if not isinstance(page_idx, int) or isinstance(page_idx, bool) or page_idx < 0:
            findings.append(MinerUFinding("invalid_page_index"))
            page_idx = None
        else:
            page_count += 1
            if page_idx in seen_pages:
                findings.append(MinerUFinding("duplicate_page_index", page_idx=page_idx))
            seen_pages.add(page_idx)
        rows = page.get("blocks")
        if not isinstance(rows, list):
            findings.append(MinerUFinding("invalid_blocks", page_idx=page_idx))
            continue
        seen_blocks: set[int] = set()
        for block in rows:
            if not isinstance(block, dict):
                findings.append(MinerUFinding("invalid_block", page_idx=page_idx))
                continue
            block_index = block.get("index")
            if not isinstance(block_index, int) or isinstance(block_index, bool) or block_index < 0:
                findings.append(MinerUFinding("invalid_block_index", page_idx=page_idx))
            else:
                block_count += 1
                if block_index in seen_blocks:
                    findings.append(
                        MinerUFinding(
                            "duplicate_block_index", page_idx=page_idx, block_index=block_index
                        )
                    )
                seen_blocks.add(block_index)
            block_type = block.get("type")
            if not isinstance(block_type, str) or not block_type.strip():
                findings.append(
                    MinerUFinding(
                        "invalid_block_type",
                        page_idx=page_idx,
                        block_index=(
                            block_index
                            if isinstance(block_index, int) and not isinstance(block_index, bool)
                            else None
                        ),
                    )
                )

    full_document = payload.get("is_full_document")
    if full_document is not None and not isinstance(full_document, bool):
        findings.append(MinerUFinding("invalid_full_document_flag"))
        full_document = None
    metadata = payload.get("metadata")
    file_suffix = _safe_provenance_string(
        metadata.get("file_suffix") if isinstance(metadata, dict) else None
    )
    producer = metadata.get("producer") if isinstance(metadata, dict) else None
    producer_version = _safe_provenance_string(
        producer.get("version") if isinstance(producer, dict) else None
    )
    extensions = payload.get("extensions")
    mineru = extensions.get("mineru") if isinstance(extensions, dict) else None
    tier = _safe_provenance_string(mineru.get("tier") if isinstance(mineru, dict) else None)
    parse_mode = _safe_provenance_string(
        mineru.get("parse_mode") if isinstance(mineru, dict) else None
    )

    return MinerUReport(
        schema=schema,
        schema_version=version,
        file_suffix=file_suffix,
        producer_version=producer_version,
        tier=tier,
        parse_mode=parse_mode,
        full_document=full_document,
        pages=page_count,
        blocks=block_count,
        findings=tuple(findings),
        full_document_required=require_full_document,
    )


def verify_langextract_jsonl(path: str | Path) -> LangExtractReport:
    """Check LangExtract character intervals against their embedded source text.

    The JSONL file is read locally. Findings contain record locations and codes, but
    never source text or extracted values.
    """
    source = Path(path)

    documents = extractions = grounded = ungrounded = 0
    findings: list[SpanFinding] = []
    try:
        discovered = source.lstat()
        if not stat.S_ISREG(discovered.st_mode):
            raise SpaError("LangExtract JSONL path must be a regular file")
        descriptor = os.open(
            source,
            os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or (
                opened.st_dev,
                opened.st_ino,
            ) != (discovered.st_dev, discovered.st_ino):
                raise SpaError("LangExtract JSONL file changed while it was opened")
            if opened.st_size > MAX_LANGEXTRACT_JSONL_BYTES:
                raise SpaError(f"LangExtract JSONL exceeds {MAX_LANGEXTRACT_JSONL_BYTES} bytes")
            total_bytes = 0
            line_number = 0
            while True:
                raw_line = stream.readline(MAX_LANGEXTRACT_RECORD_BYTES + 1)
                if not raw_line:
                    break
                line_number += 1
                total_bytes += len(raw_line)
                if len(raw_line) > MAX_LANGEXTRACT_RECORD_BYTES:
                    raise SpaError(
                        f"LangExtract JSONL record on line {line_number} exceeds "
                        f"{MAX_LANGEXTRACT_RECORD_BYTES} bytes"
                    )
                if total_bytes > MAX_LANGEXTRACT_JSONL_BYTES:
                    raise SpaError(f"LangExtract JSONL exceeds {MAX_LANGEXTRACT_JSONL_BYTES} bytes")
                try:
                    line = raw_line.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise SpaError(f"{source} is not valid UTF-8 JSONL") from exc
                if not line.strip():
                    continue
                try:
                    document = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise SpaError(
                        f"invalid JSON on line {line_number} of {source}: {exc.msg}"
                    ) from exc
                if not isinstance(document, dict):
                    raise SpaError(f"line {line_number} of {source} must be a JSON object")
                text = document.get("text")
                rows = document.get("extractions")
                if not isinstance(text, str):
                    raise SpaError(f"line {line_number} of {source} needs a string text field")
                if not isinstance(rows, list):
                    raise SpaError(f"line {line_number} of {source} needs an extractions array")

                documents += 1
                raw_id = document.get("document_id")
                document_id = raw_id if isinstance(raw_id, str) else None
                for index, extraction in enumerate(rows, start=1):
                    extractions += 1
                    where = {
                        "line": line_number,
                        "document_id": document_id,
                        "extraction": index,
                    }
                    if not isinstance(extraction, dict):
                        findings.append(SpanFinding(**where, code="invalid_extraction"))
                        continue
                    raw_class = extraction.get("extraction_class")
                    extraction_class = raw_class if isinstance(raw_class, str) else None
                    if extraction_class is None or not extraction_class:
                        findings.append(SpanFinding(**where, code="invalid_extraction_class"))
                        continue
                    value = extraction.get("extraction_text")
                    if not isinstance(value, str) or not value:
                        findings.append(
                            SpanFinding(
                                **where,
                                code="invalid_extraction_text",
                                extraction_class=extraction_class,
                            )
                        )
                        continue
                    if "char_interval" not in extraction:
                        findings.append(
                            SpanFinding(
                                **where,
                                code="missing_char_interval",
                                extraction_class=extraction_class,
                            )
                        )
                        continue
                    interval = extraction["char_interval"]
                    if interval is None:
                        ungrounded += 1
                        continue
                    if not isinstance(interval, dict):
                        findings.append(
                            SpanFinding(
                                **where,
                                code="invalid_char_interval",
                                extraction_class=extraction_class,
                            )
                        )
                        continue
                    start, end = interval.get("start_pos"), interval.get("end_pos")
                    valid_offsets = (
                        isinstance(start, int)
                        and not isinstance(start, bool)
                        and isinstance(end, int)
                        and not isinstance(end, bool)
                        and 0 <= start < end <= len(text)
                    )
                    if not valid_offsets:
                        findings.append(
                            SpanFinding(
                                **where,
                                code="invalid_offsets",
                                extraction_class=extraction_class,
                                start=start
                                if isinstance(start, int) and not isinstance(start, bool)
                                else None,
                                end=end
                                if isinstance(end, int) and not isinstance(end, bool)
                                else None,
                            )
                        )
                        continue
                    if text[start:end] != value:
                        findings.append(
                            SpanFinding(
                                **where,
                                code="text_mismatch",
                                extraction_class=extraction_class,
                                start=start,
                                end=end,
                            )
                        )
                        continue
                    grounded += 1
    except OSError as exc:
        raise SpaError(f"cannot read {source}: {exc}") from exc

    if documents == 0:
        raise SpaError(f"no annotated documents found in {source}")
    return LangExtractReport(documents, extractions, grounded, ungrounded, tuple(findings))
