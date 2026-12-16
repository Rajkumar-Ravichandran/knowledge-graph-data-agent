"""Scan the repository for secrets and leak-prone content before it goes public.

Scans git-tracked files plus untracked files that are not ignored (falls back to a directory walk
outside git). Generic rules ship with the repo: cloud keys, private keys, bearer/API tokens, JWTs,
non-placeholder emails, private IPs, internal-looking URLs, 12-digit account IDs, and Unicode
bidirectional controls that can make text display in a misleading order.

An optional private denylist adds organisation-specific terms. It is read from ``$SPA_DENYLIST``
or ``~/.spa/denylist.txt`` (one case-insensitive term per line, ``#`` comments allowed), must live
outside the repository, and its terms are never printed: findings show only ``file:line`` and a
masked match.

Add ``scan:allow`` anywhere on a line (for example ``# scan:allow``) to accept a generic finding
on that line. Denylist findings cannot be allowlisted.

Exit codes: 0 clean, 1 findings, 2 usage error.
"""

from __future__ import annotations

import argparse
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

ALLOW_MARKER = "scan:allow"
MAX_BYTES = 5 * 1024 * 1024
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".ruff_cache", ".pytest_cache"}
DENYLIST_RULE = "denylist"

ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "example.invalid")
PLACEHOLDER_ACCOUNT_IDS = {"123456789012", "210987654321"}
INTERNAL_HOST_LABELS = {"corp", "internal", "intranet", "local", "lan", "localdomain"}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    masked: str

    def format(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.masked}"


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    group: int = 0
    accept: Callable[[re.Match[str]], bool] | None = None


def _email_ok(m: re.Match[str]) -> bool:
    local, domain = m.group(1).lower(), m.group(2).lower()
    if "noreply" in local or "no-reply" in local or "noreply" in domain:
        return False
    if local == "git":
        return False
    return not any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS)


def _private_ip_ok(m: re.Match[str]) -> bool:
    return all(0 <= int(p) <= 255 for p in m.group(0).split("."))


def _account_id_ok(m: re.Match[str]) -> bool:
    s = m.group(0)
    return s not in PLACEHOLDER_ACCOUNT_IDS and len(set(s)) > 1


def _internal_url_ok(m: re.Match[str]) -> bool:
    labels = m.group("host").lower().rstrip(".").split(".")
    return len(labels) > 1 and any(lbl in INTERNAL_HOST_LABELS for lbl in labels)


def _secret_value_ok(m: re.Match[str]) -> bool:
    v = m.group("val")
    if v[0] in "<${%" or v.lower().startswith(("your", "change", "example", "dummy", "fake")):
        return False
    return len(set(v.lower()) - {"x", "*", "-", "_", "."}) > 3


RULES: list[Rule] = [
    Rule("unicode-bidi-control", re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")),
    Rule("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    Rule(
        "aws-secret-key",
        re.compile(r"(?i)aws.{0,20}?(?:secret|sk).{0,20}?[:=]\s*[\"']?[A-Za-z0-9/+]{40}\b"),
    ),
    Rule("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----")),
    Rule("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{40,})\b")),
    Rule("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    Rule("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    Rule("sk-api-key", re.compile(r"\bsk-[A-Za-z0-9_\-]{24,}")),
    Rule("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]{20,}=*")),
    Rule(
        "secret-assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret[_-]?key|client[_-]?secret|access[_-]?token|"
            r"auth[_-]?token|password|passwd)\b[\"']?\s*[:=]\s*[\"'](?P<val>[^\"'\s]{8,})[\"']"
        ),
        accept=_secret_value_ok,
    ),
    Rule(
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    ),
    Rule(
        "email",
        re.compile(r"\b([A-Za-z0-9._%+\-]+)@((?:[A-Za-z0-9\-]+\.)+[A-Za-z]{2,})\b"),
        accept=_email_ok,
    ),
    Rule(
        "private-ip",
        re.compile(
            r"(?<![\d.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|"
            r"172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})(?!\.?\d)"
        ),
        accept=_private_ip_ok,
    ),
    Rule(
        "internal-url",
        re.compile(
            r"(?i)\b(?:https?|wss?|ssh|ftp|jdbc:[a-z]+)://(?:[^\s/@'\"<>]+@)?"
            r"(?P<host>[A-Za-z0-9.\-]+)"
        ),
        accept=_internal_url_ok,
    ),
    Rule(
        "internal-host",
        re.compile(r"(?i)\b(?:[a-z0-9\-]+\.){2,}(?:corp|internal|intranet)\b"),
    ),
    Rule(
        "account-id",
        re.compile(r"(?<![0-9A-Za-z.])\d{12}(?![0-9A-Za-z])"),
        accept=_account_id_ok,
    ),
]


def mask(text: str, keep: int = 2) -> str:
    """Show only the first ``keep`` characters; never reveals the full match."""
    text = text.strip()
    keep = min(keep, max(len(text) - 1, 0))
    return text[:keep] + "*" * min(max(len(text) - keep, 1), 12) + f" (len {len(text)})"


def load_denylist(path: Path | None) -> list[str]:
    if path is None or not path.is_file():
        return []
    terms = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        term = raw.strip()
        if term and not term.startswith("#"):
            terms.append(term)
    return terms


def default_denylist_path() -> Path:
    env = os.environ.get("SPA_DENYLIST")
    return Path(env).expanduser() if env else Path.home() / ".spa" / "denylist.txt"


def compile_denylist(terms: Iterable[str]) -> re.Pattern[str] | None:
    alts = sorted({t for t in terms if t}, key=len, reverse=True)
    if not alts:
        return None
    body = "|".join(re.escape(t) for t in alts)
    return re.compile(rf"(?<![A-Za-z0-9])(?:{body})(?![A-Za-z0-9])", re.IGNORECASE)


def scan_text(
    text: str,
    path: str,
    rules: Iterable[Rule] = RULES,
    denylist: re.Pattern[str] | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    rules = list(rules)
    for lineno, line in enumerate(text.splitlines(), 1):
        if denylist is not None:
            for m in denylist.finditer(line):
                findings.append(Finding(path, lineno, DENYLIST_RULE, mask(m.group(0), keep=1)))
        if ALLOW_MARKER in line and not any(
            rule.name == "unicode-bidi-control" and rule.pattern.search(line) for rule in rules
        ):
            continue
        for rule in rules:
            for m in rule.pattern.finditer(line):
                if rule.accept is None or rule.accept(m):
                    findings.append(Finding(path, lineno, rule.name, mask(m.group(rule.group))))
    return findings


def is_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def list_files(root: Path) -> list[str]:
    """Git-tracked plus untracked-but-not-ignored files, relative to ``root``."""
    try:
        out = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ],
            check=True,
            capture_output=True,
        ).stdout
        files = sorted({f for f in out.decode("utf-8", "replace").split("\0") if f})
    except (OSError, subprocess.CalledProcessError):
        files = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                files.append(str((Path(dirpath) / name).relative_to(root)))
        files.sort()
    return [f for f in files if not (set(Path(f).parts[:-1]) & SKIP_DIRS)]


def scan_files(
    root: Path,
    files: Iterable[str],
    denylist: re.Pattern[str] | None = None,
    rules: Iterable[Rule] = RULES,
) -> tuple[list[Finding], int]:
    """Return ``(findings, files_scanned)``. Missing, oversized and binary files are skipped."""
    findings: list[Finding] = []
    scanned = 0
    rules = list(rules)
    try:
        root_fd = os.open(
            root,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
    except OSError:
        return findings, scanned
    for rel in files:
        shown = rel
        if denylist is not None and denylist.search(rel):
            shown = denylist.sub(lambda m: m.group(0)[0] + "*" * (len(m.group(0)) - 1), rel)
            m = denylist.search(rel)
            findings.append(Finding(shown, 0, DENYLIST_RULE + "-path", mask(m.group(0), keep=1)))
        parts = Path(rel).parts
        if Path(rel).is_absolute() or not parts or any(part in {".", ".."} for part in parts):
            continue
        directory_fd = os.dup(root_fd)
        file_fd = -1
        try:
            for part in parts[:-1]:
                next_fd = os.open(
                    part,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=directory_fd,
                )
                os.close(directory_fd)
                directory_fd = next_fd
            file_fd = os.open(
                parts[-1],
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
                dir_fd=directory_fd,
            )
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                continue
            with os.fdopen(file_fd, "rb") as stream:
                file_fd = -1
                data = stream.read(MAX_BYTES + 1)
        except OSError:
            continue
        finally:
            if file_fd >= 0:
                os.close(file_fd)
            os.close(directory_fd)
        if len(data) > MAX_BYTES:
            continue
        if is_binary(data):
            continue
        scanned += 1
        findings.extend(scan_text(data.decode("utf-8", "replace"), shown, rules, denylist))
    os.close(root_fd)
    return findings, scanned


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scan_sensitive", description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--denylist", help="private denylist path (default $SPA_DENYLIST or ~/.spa)")
    ap.add_argument("--no-denylist", action="store_true", help="generic rules only")
    ap.add_argument("--summary", action="store_true", help="print only the finding count")
    ap.add_argument("paths", nargs="*", help="scan only these files (relative to --root)")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"error: root {root} is not a directory", file=sys.stderr)
        return 2

    deny = None
    n_terms = 0
    if not args.no_denylist:
        dpath = Path(args.denylist).expanduser() if args.denylist else default_denylist_path()
        if dpath.is_file() and _inside(dpath, root):
            print("error: the denylist must live outside the repository", file=sys.stderr)
            return 2
        terms = load_denylist(dpath)
        n_terms = len(terms)
        deny = compile_denylist(terms)
        if args.denylist and not dpath.is_file():
            print(f"error: denylist {dpath} not found", file=sys.stderr)
            return 2

    files = args.paths or list_files(root)
    findings, scanned = scan_files(root, files, deny)
    if not args.summary:
        for f in findings:
            print(f.format())
    note = f"private denylist: {n_terms} terms" if n_terms else "private denylist: none"
    print(f"scan_sensitive: {len(findings)} finding(s) in {scanned} files ({note})")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
