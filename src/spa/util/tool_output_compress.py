"""Compress large warehouse/tool text while keeping required evidence substrings.

Pairs with TraceBench context benchmarks (log-dedupe strategy). Trend source:
agent context compressors; our twist is KG- or metric-aware required phrases.
"""

from __future__ import annotations

import re

_REPEAT_PHRASE = re.compile(r"(.+?)(?:\s*;\s*\1)+")


def _validate_compression_options(
    required_evidence: list[str], *, max_other_lines: int
) -> None:
    if not isinstance(required_evidence, list) or any(
        not isinstance(token, str) or not token.strip() for token in required_evidence
    ):
        raise ValueError("required_evidence must be a list of non-empty strings")
    if len(set(required_evidence)) != len(required_evidence):
        raise ValueError("required_evidence must not contain duplicate strings")
    if (
        isinstance(max_other_lines, bool)
        or not isinstance(max_other_lines, int)
        or max_other_lines < 0
    ):
        raise ValueError("max_other_lines must be a non-negative integer")


def collapse_repeated_phrases(text: str) -> str:
    out_lines: list[str] = []
    for line in text.splitlines():
        previous = None
        current = line
        while current != previous:
            previous = current
            current = _REPEAT_PHRASE.sub(r"\1", current)
        out_lines.append(current)
    return "\n".join(out_lines)


def dedupe_consecutive_lines(text: str) -> str:
    lines = text.splitlines()
    if not lines:
        return ""
    out: list[str] = []
    prev: str | None = None
    for line in lines:
        if line == prev:
            continue
        out.append(line)
        prev = line
    return "\n".join(out)


def normalize_tool_output(text: str) -> str:
    return dedupe_consecutive_lines(collapse_repeated_phrases(text))


def evidence_recall(text: str, required: list[str]) -> float:
    """Fraction of required substrings still present in text."""
    _validate_compression_options(required, max_other_lines=0)
    if not required:
        return 1.0
    hits = sum(1 for token in required if token in text)
    return hits / len(required)


def compress_tool_output(
    full_text: str,
    required_evidence: list[str],
    *,
    max_other_lines: int = 8,
) -> str:
    """Return one string suitable for agent context; evidence lines first."""
    _validate_compression_options(required_evidence, max_other_lines=max_other_lines)
    normalized = normalize_tool_output(full_text)
    if not normalized.strip():
        return full_text

    evidence_lines: list[str] = []
    other_lines: list[str] = []
    for line in normalized.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(token in stripped for token in required_evidence):
            evidence_lines.append(stripped)
        else:
            other_lines.append(stripped)

    parts: list[str] = []
    if evidence_lines:
        parts.append("\n".join(evidence_lines))
    if other_lines:
        tail = "\n".join(other_lines[:max_other_lines])
        if tail and (not parts or tail not in parts[0]):
            parts.append(tail)
    if not parts:
        return normalized[:2000]
    return "\n\n".join(parts)


def compress_tool_output_calls(
    full_text: str,
    required_evidence: list[str],
    *,
    max_calls: int = 3,
    max_other_lines: int = 8,
) -> list[str]:
    """Return context calls with evidence first; the call limit may drop other context."""
    _validate_compression_options(required_evidence, max_other_lines=max_other_lines)
    if isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls < 1:
        raise ValueError("max_calls must be a positive integer")
    normalized = normalize_tool_output(full_text)
    if not normalized.strip():
        return [full_text]

    evidence_lines: list[str] = []
    other_lines: list[str] = []
    for line in normalized.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(token in stripped for token in required_evidence):
            evidence_lines.append(stripped)
        else:
            other_lines.append(stripped)

    calls: list[str] = []
    if evidence_lines:
        calls.append("\n".join(evidence_lines))
    if other_lines:
        tail = "\n".join(other_lines[:max_other_lines])
        if tail and (not calls or tail not in calls[0]):
            calls.append(tail)
    if not calls:
        calls = [normalized[:2000]]
    return calls[:max_calls]
