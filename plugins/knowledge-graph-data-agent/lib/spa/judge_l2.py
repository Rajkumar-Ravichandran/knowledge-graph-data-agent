"""Validate an L2 reviewer scorecard and its verdict consistency."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

DIMENSIONS = (
    "Answers the question",
    "Correctness",
    "Rigor",
    "Grounding",
    "Caveats",
    "Clarity",
)


@dataclass(frozen=True)
class DimensionScore:
    dimension: str
    score: int
    note: str


@dataclass(frozen=True)
class L2Verdict:
    verdict: str
    scores: tuple[DimensionScore, ...]
    fixes: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return self.verdict == "pass"

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict.upper(),
            "scores": [asdict(score) for score in self.scores],
            "fixes": list(self.fixes),
        }

    def render(self) -> str:
        lines = [f"L2 verdict: {self.verdict.upper()}"]
        lines.extend(
            f"  [{'ok' if score.score >= 3 else 'FAIL'}] {score.dimension}: "
            f"{score.score} — {score.note}"
            for score in self.scores
        )
        if self.fixes:
            lines.append("  Fixes:")
            lines.extend(f"    - {fix}" for fix in self.fixes)
        return "\n".join(lines)


def _parse_fixes(text: str) -> list[str]:
    matches = list(re.finditer(r"(?im)^fixes:[ \t]*(.*)$", text))
    if len(matches) != 1:
        raise ValueError("scorecard must contain exactly one `fixes:` field")

    inline = matches[0].group(1).strip()
    if inline == "[]":
        return []
    if inline:
        if inline.startswith("["):
            try:
                values = json.loads(inline)
            except json.JSONDecodeError as exc:
                raise ValueError("inline fixes must be a JSON list of strings") from exc
            if not isinstance(values, list) or not all(
                isinstance(value, str) and value.strip() for value in values
            ):
                raise ValueError("inline fixes must be a JSON list of non-empty strings")
            return [value.strip() for value in values]
        return [inline]

    fixes = []
    for line in text[matches[0].end() :].splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("- "):
            break
        fix = stripped[2:].strip()
        if not fix:
            raise ValueError("fixes list cannot contain an empty item")
        fixes.append(fix)
    return fixes


def parse_l2_review(text: str) -> L2Verdict:
    """Parse and validate the scorecard format documented by the judge skill."""
    scores: dict[str, DimensionScore] = {}
    by_folded_name = {name.casefold(): name for name in DIMENSIONS}
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells and cells[0].casefold() == "dimension":
            continue
        if cells and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        if len(cells) != 3:
            raise ValueError(
                f"table row {line_number} must have Dimension, Score, and Note columns"
            )

        dimension = by_folded_name.get(cells[0].casefold())
        if dimension is None:
            raise ValueError(f"table row {line_number} has unknown dimension {cells[0]!r}")
        if dimension in scores:
            raise ValueError(f"dimension {dimension!r} appears more than once")
        if not re.fullmatch(r"[1-5]", cells[1]):
            raise ValueError(f"{dimension!r} score must be an integer from 1 to 5")
        if not cells[2]:
            raise ValueError(f"{dimension!r} needs a review note")
        scores[dimension] = DimensionScore(dimension, int(cells[1]), cells[2])

    missing = [dimension for dimension in DIMENSIONS if dimension not in scores]
    if missing:
        raise ValueError("scorecard is missing dimensions: " + ", ".join(missing))

    verdicts = re.findall(r"(?im)^[ \t]*verdict:[ \t]*(pass|fail)[ \t]*$", text)
    if len(verdicts) != 1:
        raise ValueError("scorecard must contain exactly one `verdict: pass|fail` field")
    verdict = verdicts[0].lower()
    fixes = _parse_fixes(text)
    has_low_score = any(score.score <= 2 for score in scores.values())
    if verdict == "pass" and (has_low_score or fixes):
        raise ValueError("a passing scorecard needs every score above 2 and an empty fixes list")
    if verdict == "fail" and (not has_low_score or not fixes):
        raise ValueError("a failing scorecard needs a score of 2 or lower and at least one fix")

    return L2Verdict(verdict, tuple(scores[name] for name in DIMENSIONS), tuple(fixes))
