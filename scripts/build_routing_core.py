#!/usr/bin/env python3
"""Generate hooks/routing-core.md from AGENTS.md.

AGENTS.md is the single readable source of the routing core. The plugin's session-start
hook injects a trimmed copy so a plugin user gets the same rules without reading the file.
Content meant only for people maintaining this repository is removed in two ways:

- a block wrapped in ``<!-- maintainer-only -->`` ... ``<!-- /maintainer-only -->``;
- a heading whose text ends with ``(maintainer-only)``, together with everything below it
  up to the next heading of the same or a higher level.

Usage::

    python scripts/build_routing_core.py            # write hooks/routing-core.md
    python scripts/build_routing_core.py --check    # exit 1 if the file is stale
    python scripts/build_routing_core.py --stdout   # print, write nothing
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "AGENTS.md"
TARGET = REPO / "hooks" / "routing-core.md"

HEADER = (
    "<!-- Generated from AGENTS.md by scripts/build_routing_core.py. Do not edit by hand. -->\n"
)

_BLOCK_OPEN = re.compile(r"^\s*<!--\s*maintainer-only\s*-->\s*$", re.IGNORECASE)
_BLOCK_CLOSE = re.compile(r"^\s*<!--\s*/\s*maintainer-only\s*-->\s*$", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_MAINTAINER_HEADING = re.compile(r"\(maintainer-only\)\s*$", re.IGNORECASE)
_FENCE = re.compile(r"^\s*(```|~~~)")


class RoutingCoreError(ValueError):
    """AGENTS.md has an unbalanced maintainer-only marker."""


def strip_maintainer_only(text: str) -> str:
    """Return ``text`` with every maintainer-only block and section removed."""
    out: list[str] = []
    in_block = False
    skip_level: int | None = None
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        if _FENCE.match(line):
            in_fence = not in_fence
        if not in_fence:
            if _BLOCK_OPEN.match(line):
                if in_block:
                    raise RoutingCoreError(f"line {lineno}: nested maintainer-only block")
                in_block = True
                continue
            if _BLOCK_CLOSE.match(line):
                if not in_block:
                    raise RoutingCoreError(f"line {lineno}: closing marker without an opener")
                in_block = False
                continue
            heading = _HEADING.match(line)
            if heading and not in_block:
                level = len(heading.group(1))
                if skip_level is not None and level <= skip_level:
                    skip_level = None
                if skip_level is None and _MAINTAINER_HEADING.search(heading.group(2)):
                    skip_level = level
                    continue
        if in_block or skip_level is not None:
            continue
        out.append(line)
    if in_block:
        raise RoutingCoreError("unterminated maintainer-only block")
    return _collapse_blank_lines("\n".join(out))


def _collapse_blank_lines(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n") + "\n"


def render(source_text: str) -> str:
    return HEADER + "\n" + strip_maintainer_only(source_text)


def build(source: Path = SOURCE) -> str:
    if not source.is_file():
        raise FileNotFoundError(f"{source} not found")
    return render(source.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", type=Path, default=SOURCE)
    ap.add_argument("--target", type=Path, default=TARGET)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="exit 1 if the target is stale")
    mode.add_argument("--stdout", action="store_true", help="print instead of writing")
    args = ap.parse_args(argv)

    try:
        content = build(args.source)
    except (FileNotFoundError, RoutingCoreError) as exc:
        print(f"build_routing_core: {exc}", file=sys.stderr)
        return 2

    if args.stdout:
        sys.stdout.write(content)
        return 0
    if args.check:
        current = args.target.read_text(encoding="utf-8") if args.target.is_file() else None
        if current != content:
            print(f"{args.target} is stale; run scripts/build_routing_core.py", file=sys.stderr)
            return 1
        return 0
    args.target.parent.mkdir(parents=True, exist_ok=True)
    args.target.write_text(content, encoding="utf-8")
    print(f"wrote {args.target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
