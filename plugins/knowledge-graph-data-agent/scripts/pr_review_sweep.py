#!/usr/bin/env python3
"""Deterministic review sweep over open pull requests, via the GitHub CLI (`gh`).

    python scripts/pr_review_sweep.py --repo <your-org>/<repo>            # dry run: print findings
    python scripts/pr_review_sweep.py --repo <your-org>/<repo> --apply    # also comment on PRs
    python scripts/pr_review_sweep.py --repo <your-org>/<repo> --pr 42 --json

Scope: only PRs whose title contains `[requirement]` or `[code]` are reviewed; every other PR
is left alone (it still counts when checking which files several PRs touch). Draft PRs wait
until they are marked ready. A PR is reviewed once per head commit; `--force` re-reviews.

Checks per PR: which knowledge graph files it touches (staged drafts vs live nodes), whether
a `[requirement]` PR strays into code, whether a `[code]` PR edits live KG nodes directly or
changes code without tests, and which files overlap with other open PRs. With
`--fetch-drafts`, each staged draft's `change_type` and `target_node` are read from the PR head.

No model calls happen here; the output is structured input for a reviewer or a review skill.
State (reviewed head commits) is kept in `~/.spa/pr_review_state.json`.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from spa.paths import spa_home

TAGS = ("[requirement]", "[code]")
KG_PREFIX = "knowledge_graph/"
STAGED_PREFIX = "knowledge_graph/_staged/"
CODE_PREFIXES = ("src/", "scripts/", "mcp_server/", "graph/", "hooks/", "eval/")
PR_FIELDS = "number,title,author,headRefOid,url,isDraft,files"

Runner = Callable[[list[str]], str]


@dataclass
class Finding:
    number: int
    title: str
    kind: str  # requirement | code
    url: str
    head: str
    files: dict[str, list[str]] = field(default_factory=dict)
    drafts: list[dict] = field(default_factory=list)
    overlaps: dict[str, list[int]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    verdict: str = "ok"  # ok | attention


def gh(args: list[str]) -> str:
    try:
        res = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    except FileNotFoundError as e:
        raise SystemExit("the GitHub CLI `gh` is required: https://cli.github.com") from e
    if res.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {res.stderr.strip()[:300]}")
    return res.stdout


def pr_kind(title: str) -> str | None:
    lowered = title.lower()
    if "[requirement]" in lowered:
        return "requirement"
    if "[code]" in lowered:
        return "code"
    return None


def classify_file(path: str) -> str:
    if path.startswith(STAGED_PREFIX):
        return "kg_staged"
    if path.startswith(KG_PREFIX):
        name = path.rsplit("/", 1)[-1]
        return (
            "kg_meta"
            if name in {"INDEX.md", "SCHEMA.md", "SOURCES.md"} or "/_" in path
            else "kg_live"
        )
    if path.startswith("tests/"):
        return "tests"
    if path.startswith(CODE_PREFIXES) or path.endswith((".py", ".sh")):
        return "code"
    if path.startswith("docs/") or path.endswith(".md"):
        return "docs"
    return "other"


def list_open_prs(repo: str, run: Runner = gh, limit: int = 100) -> list[dict]:
    out = run(
        [
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--limit",
            str(limit),
            "--json",
            PR_FIELDS,
        ]
    )
    return json.loads(out or "[]")


def read_draft(repo: str, path: str, ref: str, run: Runner = gh) -> dict:
    raw = json.loads(run(["api", f"repos/{repo}/contents/{path}?ref={ref}"]))
    text = base64.b64decode(raw.get("content", "")).decode("utf-8", "replace")
    m = re.match(r"\A---\s*\n(.*?)\n---", text, re.S)
    meta = yaml.safe_load(m.group(1)) if m else {}
    staging = meta.get("staging") if isinstance(meta, dict) else None
    staging = staging if isinstance(staging, dict) else {}
    return {
        "path": path,
        "id": (meta or {}).get("id"),
        "change_type": staging.get("change_type"),
        "target_node": staging.get("target_node"),
        "has_evidence": bool(staging.get("evidence")),
    }


def review_pr(
    pr: dict,
    kind: str,
    touched_by: dict[str, list[int]],
    repo: str,
    fetch_drafts: bool = False,
    run: Runner = gh,
) -> Finding:
    paths = [f["path"] for f in pr.get("files") or []]
    f = Finding(pr["number"], pr["title"], kind, pr.get("url", ""), pr.get("headRefOid", ""))
    groups: dict[str, list[str]] = defaultdict(list)
    for p in paths:
        groups[classify_file(p)].append(p)
    f.files = dict(sorted(groups.items()))
    f.overlaps = {
        p: [n for n in touched_by[p] if n != f.number]
        for p in paths
        if len(touched_by.get(p, [])) > 1
    }

    if kind == "requirement":
        if groups.get("code"):
            f.notes.append(
                f"[requirement] PR changes {len(groups['code'])} code file(s); split them "
                "into a [code] PR"
            )
        if not (groups.get("kg_staged") or groups.get("kg_live") or groups.get("docs")):
            f.notes.append("[requirement] PR has no knowledge graph or docs changes")
    else:
        if groups.get("kg_live"):
            f.notes.append(
                f"[code] PR edits {len(groups['kg_live'])} live KG node(s) directly; "
                "propose KG changes as staged drafts"
            )
        if groups.get("code") and not groups.get("tests"):
            f.notes.append("[code] PR changes code but no tests")
    if groups.get("kg_live") and "knowledge_graph/INDEX.md" not in paths:
        f.notes.append("live KG nodes changed but INDEX.md did not; run `spa kg index`")
    if f.overlaps:
        f.notes.append(f"{len(f.overlaps)} file(s) also changed by other open PRs")
    if fetch_drafts:
        for p in groups.get("kg_staged", []):
            if p.endswith(".md") and "/_rejected/" not in p:
                try:
                    d = read_draft(repo, p, f.head, run)
                except Exception as e:  # a deleted or unreadable file is a note, not a crash
                    f.notes.append(f"could not read {p}: {e}")
                    continue
                f.drafts.append(d)
                if d["change_type"] not in {"new", "update", "deprecate"} or not d["target_node"]:
                    f.notes.append(f"{p}: staging block incomplete (change_type/target_node)")
                elif not d["has_evidence"]:
                    f.notes.append(f"{p}: staging block has no evidence")
    f.verdict = "attention" if f.notes else "ok"
    return f


_MD_SPECIAL = re.compile(r"([\\`*_\[\]()<>!|~{}])")
_ZWSP = "\u200b"


def inert(text: object, limit: int = 300) -> str:
    """Text from a PR (paths, draft fields, error messages) made safe to put in a comment: one
    line, Markdown characters escaped (no code-span breakout, links or images), and `@`, `#`
    and `://` broken with a zero-width space so nobody is mentioned, nothing is cross-linked
    and no URL is auto-linked."""
    s = re.sub(r"[\x00-\x1f\x7f\u2028\u2029]+", " ", str(text))[:limit]
    s = _MD_SPECIAL.sub(r"\\\1", s)
    return s.replace("@", "@" + _ZWSP).replace("#", "#" + _ZWSP).replace("://", ":" + _ZWSP + "//")


def render_comment(f: Finding) -> str:
    head = f.head[:7] if re.fullmatch(r"[0-9a-f]{7,40}", f.head or "") else "unknown"
    lines = [f"**Automated sweep** (head `{head}`): {f.verdict}", ""]
    for group, paths in f.files.items():
        lines.append(f"- {group}: {len(paths)} file(s)")
    if f.drafts:
        lines.append("")
        lines += [
            f"- draft {inert(d['id'])}: {inert(d['change_type'])} -> {inert(d['target_node'])}"
            for d in f.drafts
        ]
    if f.notes:
        lines += ["", "Notes:"] + [f"- {inert(n, 500)}" for n in f.notes]
    lines += ["", "_Deterministic checks only. A maintainer makes the merge decision._"]
    return "\n".join(lines)


def state_path() -> Path:
    return Path(os.environ.get("SPA_PR_SWEEP_STATE") or spa_home() / "pr_review_state.json")


def load_state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"reviewed": {}}


def sweep(
    repo: str,
    run: Runner = gh,
    only: int | None = None,
    force: bool = False,
    apply: bool = False,
    fetch_drafts: bool = False,
    state_file: Path | None = None,
) -> dict:
    state_file = state_file or state_path()
    state = load_state(state_file)
    prs = list_open_prs(repo, run)
    touched_by: dict[str, list[int]] = defaultdict(list)
    for pr in prs:
        for fl in pr.get("files") or []:
            touched_by[fl["path"]].append(pr["number"])

    findings, skipped = [], []
    for pr in prs:
        n = pr["number"]
        if only is not None and n != only:
            continue
        kind = pr_kind(pr.get("title", ""))
        if kind is None:
            skipped.append({"number": n, "reason": "no [requirement] or [code] tag"})
            continue
        if pr.get("isDraft"):
            skipped.append({"number": n, "reason": "draft PR"})
            continue
        if not force and state["reviewed"].get(str(n)) == pr.get("headRefOid"):
            skipped.append({"number": n, "reason": "already reviewed at this head"})
            continue
        finding = review_pr(pr, kind, touched_by, repo, fetch_drafts, run)
        findings.append(finding)
        if apply:
            run(["pr", "comment", str(n), "--repo", repo, "--body", render_comment(finding)])
            state["reviewed"][str(n)] = finding.head
    if apply:
        state["last_sweep"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state, indent=1), encoding="utf-8")
    return {
        "repo": repo,
        "applied": apply,
        "findings": [asdict(f) for f in findings],
        "skipped": skipped,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True, help="owner/name")
    ap.add_argument("--pr", type=int, default=None, help="only this PR number")
    ap.add_argument("--apply", action="store_true", help="comment on PRs and record state")
    ap.add_argument("--force", action="store_true", help="re-review PRs already seen at this head")
    ap.add_argument("--fetch-drafts", action="store_true", help="read staged drafts from PR heads")
    ap.add_argument("--state-file", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        result = sweep(
            args.repo, gh, args.pr, args.force, args.apply, args.fetch_drafts, args.state_file
        )
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=1))
        return 0
    mode = "APPLIED" if args.apply else "DRY RUN (no comments posted)"
    print(f"{mode}: {len(result['findings'])} PR(s) reviewed, {len(result['skipped'])} skipped")
    for f in result["findings"]:
        print(f"\n#{f['number']} [{f['kind']}] {f['title']} -> {f['verdict']}")
        for note in f["notes"]:
            print(f"  - {note}")
    for s in result["skipped"]:
        print(f"skipped #{s['number']}: {s['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
