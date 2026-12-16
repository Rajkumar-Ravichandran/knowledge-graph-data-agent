"""Scanner tests. Every fake secret is assembled at runtime so this file stays scan-clean."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "scan_sensitive.py"
_spec = importlib.util.spec_from_file_location("scan_sensitive", SCRIPT)
scan = importlib.util.module_from_spec(_spec)
sys.modules["scan_sensitive"] = scan
_spec.loader.exec_module(scan)


def j(*parts: str) -> str:
    return "".join(parts)


AT = "@"
DOT = "."

POSITIVES = {
    "aws-access-key": j("key = ", "AK", "IA", "Q7XW3MZP4LKD9RTB"),
    "private-key": j("-----BEGIN ", "RSA ", "PRIVATE", " KEY-----"),
    "github-token": j("gh", "p_", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"),
    "slack-token": j("xo", "xb-", "1234567890-abcdefghij"),
    "bearer-token": j("Authorization: ", "Bearer ", "abcDEF123456ghiJKL789mnoPQR"),
    "secret-assignment": j("api", "_key", ' = "', "q8Zr2LmN0vXw4Tb", '"'),
    "jwt": j(
        "ey",
        "JhbGciOiJIUzI1NiJ9",
        DOT,
        "ey",
        "JzdWIiOiIxMjM0NTY3ODkwIn0",
        DOT,
        "dozjgNryP4J3jVmNHl0w",
    ),
    "email": j("contact ", "jane", DOT, "doe", AT, "acme-widgets", DOT, "com"),
    "private-ip": j("host = ", "10", DOT, "12", DOT, "3", DOT, "44"),
    "internal-url": j("see ", "https", "://", "wiki", DOT, "corp", DOT, "acme", DOT, "com/page"),
    "internal-host": j("db = ", "pg01", DOT, "data", DOT, "internal"),
    "account-id": j("account ", "4821", "9375", "1046"),
}

NEGATIVES = [
    j("author = template", AT, "example", DOT, "com"),
    j("bot ", "12345+bot", AT, "users", DOT, "noreply", DOT, "github", DOT, "com"),
    j("git clone git", AT, "github", DOT, "com:acme/repo.git"),
    j("loopback ", "127", DOT, "0", DOT, "0", DOT, "1"),
    j("public ", "8", DOT, "8", DOT, "8", DOT, "8"),
    j("version ", "10", DOT, "4", DOT, "2"),
    j("placeholder ", "1234", "5678", "9012"),
    j("zeros ", "0000", "0000", "0000"),
    j("thirteen ", "1700", "0000", "00001"),
    j("decimal 0", DOT, "7057", "5604", "7083"),
    j("api", "_key", ' = "', "<your-api-key>", '"'),
    j("pass", "word", ' = "', "xxxxxxxxxxxx", '"'),
    "threading.local()",
    j("https", "://", "github", DOT, "com/acme/repo"),
    j("http", "://", "localhost:8080"),
    "Bearer <token>",
]


@pytest.mark.parametrize(("rule", "line"), sorted(POSITIVES.items()))
def test_generic_rules_fire(rule, line):
    findings = scan.scan_text(line, "f.txt")
    assert rule in {f.rule for f in findings}, findings


@pytest.mark.parametrize("line", NEGATIVES)
def test_generic_rules_quiet_on_safe_content(line):
    assert scan.scan_text(line, "f.txt") == []


def test_allow_marker_suppresses_generic_findings():
    line = POSITIVES["private-ip"] + "  # " + "scan:" + "allow"
    assert scan.scan_text(line, "f.txt") == []


@pytest.mark.parametrize(
    "codepoint",
    [0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)],
)
def test_generic_scanner_flags_bidi_controls_without_emitting_hidden_character(codepoint):
    hidden_control = chr(codepoint)
    [finding] = scan.scan_text(f"visible{hidden_control}hidden", "SKILL.md")

    assert finding.rule == "unicode-bidi-control"
    assert hidden_control not in finding.format()


def test_allow_marker_cannot_suppress_bidi_control_finding():
    hidden_control = chr(0x202E)
    [finding] = scan.scan_text(f"visible{hidden_control}hidden  # scan:allow", "SKILL.md")

    assert finding.rule == "unicode-bidi-control"
    assert hidden_control not in finding.format()


def test_findings_are_masked():
    secret = POSITIVES["aws-access-key"].split(" = ")[1]
    [finding] = scan.scan_text(POSITIVES["aws-access-key"], "f.txt")
    assert secret not in finding.format()
    assert finding.format().startswith("f.txt:1: [aws-access-key] AK*")


def test_mask_never_returns_full_text():
    for text in ["x", "ab", "abc", "longer-secret-value"]:
        shown = scan.mask(text, keep=2).split(" (len")[0]
        assert text not in shown
    assert scan.mask("zebra", keep=1) == "z**** (len 5)"


# ------------------------------------------------------------------ denylist


TERM_A = j("zyn", "trix")
TERM_B = j("blue ", "her", "on")


@pytest.fixture
def denylist_file(tmp_path):
    d = tmp_path / "private"
    d.mkdir()
    p = d / "denylist.txt"
    p.write_text(f"# comment\n{TERM_A}\n\n{TERM_B}\n")
    return p


def test_load_and_compile_denylist(denylist_file):
    terms = scan.load_denylist(denylist_file)
    assert terms == [TERM_A, TERM_B]
    pat = scan.compile_denylist(terms)
    assert pat.search(f"table {TERM_A.upper()}_events")
    assert pat.search(f"the {TERM_B.title()} rollout")
    assert not pat.search(f"{TERM_A}ian")
    assert scan.compile_denylist([]) is None
    assert scan.load_denylist(None) == []


def test_denylist_findings_masked_and_not_allowlistable(denylist_file):
    pat = scan.compile_denylist(scan.load_denylist(denylist_file))
    text = f"ok line\nuses {TERM_A} data  # scan:allow\n"
    findings = scan.scan_text(text, "notes.md", denylist=pat)
    assert [(f.line, f.rule) for f in findings] == [(2, "denylist")]
    out = findings[0].format()
    assert TERM_A not in out.lower()
    assert out.startswith("notes.md:2: [denylist] z*")


def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    return repo


@pytest.mark.parametrize("link_kind", ["file", "directory"])
def test_scan_files_never_follows_symlinks_outside_repository(tmp_path, link_kind):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text(POSITIVES["private-key"] + "\n")

    if link_kind == "file":
        (repo / "secret.txt").symlink_to(secret)
        paths = ["secret.txt"]
    else:
        (repo / "linked").symlink_to(outside, target_is_directory=True)
        paths = ["linked/secret.txt"]

    findings, scanned = scan.scan_files(repo, paths)

    assert findings == []
    assert scanned == 0


def test_main_end_to_end(tmp_path, denylist_file, capsys):
    repo = _git_repo(tmp_path)
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "clean.py").write_text("x = 1\n")
    (repo / "ignored.txt").write_text(POSITIVES["private-ip"] + "\n")
    (repo / "blob.bin").write_bytes(b"\x00\x01" + POSITIVES["aws-access-key"].encode())
    venv = repo / ".venv" / "lib"
    venv.mkdir(parents=True)
    (venv / "site.py").write_text(POSITIVES["email"] + "\n")

    assert scan.main(["--root", str(repo), "--denylist", str(denylist_file)]) == 0

    (repo / "leak.md").write_text(f"line one\n{POSITIVES['jwt']}\nmentions {TERM_B}\n")
    (repo / f"{TERM_A}_notes.txt").write_text("hello\n")
    capsys.readouterr()
    assert scan.main(["--root", str(repo), "--denylist", str(denylist_file)]) == 1
    out = capsys.readouterr().out
    assert "leak.md:2: [jwt]" in out
    assert "leak.md:3: [denylist]" in out
    assert "[denylist-path]" in out
    assert TERM_A not in out.lower() and TERM_B not in out.lower()
    assert "ignored.txt" not in out and ".venv" not in out and "blob.bin" not in out
    assert "private denylist: 2 terms" in out

    capsys.readouterr()
    assert scan.main(["--root", str(repo), "--no-denylist", "--summary"]) == 1
    out = capsys.readouterr().out
    assert out.strip().startswith("scan_sensitive: 1 finding")


def test_main_rejects_denylist_inside_repo(tmp_path):
    repo = _git_repo(tmp_path)
    inside = repo / "denylist.txt"
    inside.write_text(TERM_A + "\n")
    assert scan.main(["--root", str(repo), "--denylist", str(inside)]) == 2


def test_main_missing_explicit_denylist(tmp_path):
    repo = _git_repo(tmp_path)
    assert scan.main(["--root", str(repo), "--denylist", str(tmp_path / "nope.txt")]) == 2


def test_env_denylist_path(monkeypatch, denylist_file):
    monkeypatch.setenv("SPA_DENYLIST", str(denylist_file))
    assert scan.default_denylist_path() == denylist_file
    monkeypatch.delenv("SPA_DENYLIST")
    assert scan.default_denylist_path() == Path.home() / ".spa" / "denylist.txt"


def test_walk_fallback_outside_git(tmp_path):
    (tmp_path / "a.txt").write_text("x\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "b.txt").write_text("y\n")
    files = scan.list_files(tmp_path)
    assert "a.txt" in files and not any(".venv" in f for f in files)
