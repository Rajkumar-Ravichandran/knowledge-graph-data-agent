"""Validate source spans in local LangExtract JSONL exports."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from spa.errors import SpaError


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


def verify_langextract_jsonl(path: str | Path) -> LangExtractReport:
    """Check LangExtract character intervals against their embedded source text.

    The JSONL file is read locally. Findings contain record locations and codes, but
    never source text or extracted values.
    """
    source = Path(path)
    if not source.is_file():
        raise SpaError(f"no such LangExtract JSONL file: {source}")

    documents = extractions = grounded = ungrounded = 0
    findings: list[SpanFinding] = []
    try:
        with source.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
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
    except UnicodeDecodeError as exc:
        raise SpaError(f"{source} is not valid UTF-8 JSONL") from exc
    except OSError as exc:
        raise SpaError(f"cannot read {source}: {exc}") from exc

    if documents == 0:
        raise SpaError(f"no annotated documents found in {source}")
    return LangExtractReport(documents, extractions, grounded, ungrounded, tuple(findings))
