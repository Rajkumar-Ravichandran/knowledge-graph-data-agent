#!/usr/bin/env python3
"""Build portable AutoFA-style discover card exports from eval failure rows.

Maps tier-1 SkillEvaluator rollups (and similar row shapes) into the JSON
``tracebench autofa-discover-import`` accepts. No AutoFA CLI or LLM judges.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.build_skillevaluator_discover_summary import _load_rows  # noqa: E402

_PATTERN_SAFE = re.compile(r"[^a-z0-9_.-]+")
_SEVERITY_CONFIDENCE = {
    "critical": "high",
    "high": "high",
    "medium": "medium",
    "low": "low",
}


def _card_id(skill_id: str) -> str:
    base = skill_id.strip().replace("/", "_")[:80]
    return _PATTERN_SAFE.sub("-", base.lower()) or "skill-failure"


def _pattern(row: dict[str, Any]) -> str:
    finding_id = row.get("finding_id")
    if isinstance(finding_id, str) and finding_id.strip():
        cleaned = finding_id.strip().replace(".", "_")
        return _PATTERN_SAFE.sub("_", cleaned.lower())[:64]
    tier = row.get("tier", 1)
    return f"skillevaluator_tier{int(tier)}"


def _confidence(row: dict[str, Any]) -> str:
    severity = row.get("severity")
    if isinstance(severity, str):
        mapped = _SEVERITY_CONFIDENCE.get(severity.lower())
        if mapped:
            return mapped
    return "medium"


def build_autofa_export(
    rows_doc: dict[str, Any],
    *,
    export_id: str,
    source_label: str = "kga.skillevaluator.tier1",
) -> dict[str, Any]:
    failures = [row for row in rows_doc["skill_results"] if not row["success"]]
    if not failures:
        raise ValueError("autofa export requires at least one failed skill row")
    cards: list[dict[str, Any]] = []
    for row in failures:
        skill_id = row["skill_id"]
        reason = row.get("failure_reason") or "Skill gate did not pass"
        tier = row.get("tier", 1)
        detail = f"skill={skill_id}; tier={tier}; source={source_label}; {reason}"
        cards.append(
            {
                "id": _card_id(skill_id),
                "pattern": _pattern(row),
                "confidence": _confidence(row),
                "excerpts": [
                    {
                        "role": "failure_evidence",
                        "redacted_text": detail[:240],
                    }
                ],
            }
        )
    return {
        "schema_version": 1,
        "export_id": export_id,
        "cards": cards,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rows",
        type=Path,
        required=True,
        help="discover rows JSON (evaluator_version + skill_results[])",
    )
    parser.add_argument("--export-id", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        loaded = _load_rows(args.rows)
        export = build_autofa_export(loaded, export_id=args.export_id)
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(export, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(export['cards'])} card(s) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
