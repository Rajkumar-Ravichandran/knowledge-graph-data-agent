#!/usr/bin/env python3
"""Post an approved message to Slack through an incoming webhook. Dry run by default.

    python scripts/slack_bridge.py post --file summary.md
        -> prints the exact payload and its digest; sends nothing

Sending needs a person, in one of two ways:

- At a terminal: `post --file summary.md --approve <digest>` shows the payload again and asks
  `Send? [y/N]` on the terminal. With no terminal attached (an agent's shell, CI) it refuses.
- Without a terminal: the reviewer keeps a secret in `SPA_SLACK_APPROVAL_KEY` in their own
  environment (never the agent's), runs `token --file summary.md` to get an HMAC of the exact
  payload, and hands that token over: `post --file summary.md --approve <token>`. Only someone
  holding the key can produce a valid token, and any edit to the message invalidates it.

Other safeguards: the webhook URL comes only from the environment (`SPA_SLACK_WEBHOOK_URL` by
default), is never printed, and must be https on an allowed host (`hooks.slack.com` unless
`SPA_SLACK_ALLOWED_HOSTS` lists others); messages that look like they contain secrets are
refused, including spaced-out or zero-width-split variants; and a message already posted is
not re-sent unless `--allow-repost`. Post history lives in `~/.spa/slack/posted.json`.

    python scripts/slack_bridge.py parse-reply "approve, ship it"   # reviewer reply -> decision
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

from spa.paths import spa_home

DEFAULT_WEBHOOK_ENV = "SPA_SLACK_WEBHOOK_URL"
APPROVAL_KEY_ENV = "SPA_SLACK_APPROVAL_KEY"
ALLOWED_HOSTS_ENV = "SPA_SLACK_ALLOWED_HOSTS"
DEFAULT_ALLOWED_HOSTS = ("hooks.slack.com",)
MAX_CHARS = 35_000
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"hooks\.slack\.com/(services|workflows)/[A-Za-z0-9/]+"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}"),
    re.compile(
        r"(?i)\b(password|passwd|pwd|secret|api[\s_-]?key|access[\s_-]?key|token)"
        r"[\"']?\s*[:=]\s*[\"']?\S{8,}"
    ),
]
# Token-shaped rules applied again after removing the padding used to slip a secret past a
# filter: zero-width and other format characters, full-width look-alikes (NFKC), and spaces or
# punctuation between characters. Keyword rules (`password = ...`) are not squashed, because
# prose after "token:" would run together into one long value; they run on a copy where only
# letter-by-letter spacing ("t o k e n") is closed up.
SQUASHED_PATTERNS = [
    re.compile(r"akia[0-9a-z]{16}"),
    re.compile(r"begin[a-z]*privatekey"),
    re.compile(r"xox[abprs][a-z0-9]{10,}"),
    re.compile(r"gh[pousr][a-z0-9]{30,}"),
    re.compile(r"hooksslackcom(services|workflows)"),
]
_PADDING = re.compile(r"[\s`*_~|'\".,\-()\[\]{}<>]+")
_SPACED_LETTERS = re.compile(r"\b(?:\w[ \t._-]){2,}\w\b")
REPLY_WORDS = {
    "approve": ("approve", "approved", "lgtm", "ship it", "yes"),
    "reject": ("reject", "rejected", "no", "decline"),
    "changes": ("changes", "request changes", "revise", "fix"),
}

Sender = Callable[[str, bytes], int]


class BridgeError(RuntimeError):
    pass


def state_path() -> Path:
    return Path(os.environ.get("SPA_SLACK_STATE") or spa_home() / "slack" / "posted.json")


def to_mrkdwn(markdown: str) -> str:
    """Convert common Markdown to Slack mrkdwn; tables become code blocks."""
    out, table = [], []

    def flush() -> None:
        if table:
            out.extend(["```", *table, "```"])
            table.clear()

    in_code = False
    for line in markdown.splitlines():
        if line.strip().startswith("```"):
            flush()
            in_code = not in_code
            out.append("```")
            continue
        if in_code:
            out.append(line)
            continue
        if line.lstrip().startswith("|"):
            if not re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", line):
                table.append(line.strip())
            continue
        flush()
        if m := re.match(r"^#{1,6}\s+(.*)$", line):
            line = f"*{m.group(1).strip()}*"
        else:
            line = re.sub(r"\*\*(.+?)\*\*", r"*\1*", line)
            line = re.sub(r"(?m)^(\s*)[-*]\s+", r"\1• ", line)
        line = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", line)
        out.append(line)
    flush()
    return "\n".join(out).strip()


def build_payload(text: str) -> dict:
    body = to_mrkdwn(text)
    if not body:
        raise BridgeError("message is empty")
    if len(body) > MAX_CHARS:
        raise BridgeError(f"message is {len(body)} characters; Slack's limit is about {MAX_CHARS}")
    return {"text": body, "mrkdwn": True}


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True).encode()


def payload_digest(payload: dict) -> str:
    """Fingerprint of the exact payload. Identifies a message; it does not authorise one."""
    return hashlib.sha256(_canonical(payload)).hexdigest()[:12]


def approval_key() -> bytes | None:
    key = os.environ.get(APPROVAL_KEY_ENV, "")
    return key.encode() if len(key) >= 16 else None


def approval_token(payload: dict, key: bytes) -> str:
    """HMAC of the exact payload under the reviewer's key. Unforgeable without the key."""
    return hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()[:24]


def _squash(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return _PADDING.sub("", text).lower()


def secret_findings(text: str) -> list[str]:
    found = [p.pattern[:40] for p in SECRET_PATTERNS if p.search(text)]
    normal = "".join(
        ch for ch in unicodedata.normalize("NFKC", text) if unicodedata.category(ch) != "Cf"
    )
    found += [p.pattern[:40] for p in SECRET_PATTERNS if normal != text and p.search(normal)]
    closed = _SPACED_LETTERS.sub(lambda m: re.sub(r"[ \t._-]", "", m.group()), normal)
    found += [p.pattern[:40] for p in SECRET_PATTERNS if closed != normal and p.search(closed)]
    squashed = _squash(text)
    found += [p.pattern[:40] for p in SQUASHED_PATTERNS if p.search(squashed)]
    return sorted(set(found))


def tty_confirm(text: str) -> bool:
    """Ask on the terminal. Refuses (False) when stdin is not a terminal."""
    if not sys.stdin.isatty():
        return False
    print("About to post this message to Slack:\n", file=sys.stderr)
    print(text, file=sys.stderr)
    answer = input("\nSend? [y/N] ")
    return answer.strip().lower() in {"y", "yes"}


def load_state(path: Path | None = None) -> dict:
    path = path or state_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"posted": {}}


def save_state(state: dict, path: Path | None = None) -> None:
    path = path or state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def http_sender(url: str, data: bytes) -> int:
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - https enforced below
        return resp.status


def allowed_hosts() -> set[str]:
    extra = os.environ.get(ALLOWED_HOSTS_ENV, "")
    return {*DEFAULT_ALLOWED_HOSTS, *(h.strip().lower() for h in extra.split(",") if h.strip())}


def webhook_url(env_name: str = DEFAULT_WEBHOOK_ENV) -> str:
    url = os.environ.get(env_name, "").strip()
    if not url:
        raise BridgeError(f"set {env_name} to your Slack incoming-webhook URL")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise BridgeError(f"{env_name} must be an https:// URL")
    if parts.username or parts.password or parts.port not in (None, 443):
        raise BridgeError(f"{env_name} may not carry credentials or a custom port")
    if (parts.hostname or "").lower() not in allowed_hosts():
        raise BridgeError(
            f"{env_name} host is not allowed; webhooks go to {', '.join(sorted(allowed_hosts()))}"
            f" (add hosts with {ALLOWED_HOSTS_ENV})"
        )
    return url


def post(
    text: str,
    approve: str | None = None,
    allow_repost: bool = False,
    env_name: str = DEFAULT_WEBHOOK_ENV,
    sender: Sender = http_sender,
    state_file: Path | None = None,
    confirm: Callable[[str], bool] = tty_confirm,
) -> dict:
    """Dry run unless approved. Returns what happened.

    With `SPA_SLACK_APPROVAL_KEY` set, `approve` must be the reviewer's HMAC token for this
    payload. Without it, `approve` must be the payload digest and `confirm` (a terminal
    prompt by default) must say yes.
    """
    payload = build_payload(text)
    digest = payload_digest(payload)
    if found := secret_findings(text) or secret_findings(payload["text"]):
        raise BridgeError(
            f"refusing: message looks like it contains a secret ({len(found)} rule(s))"
        )
    key = approval_key()
    state = load_state(state_file)
    already = state["posted"].get(digest)
    if approve is None:
        mode = "key" if key else "interactive"
        return {
            "sent": False,
            "digest": digest,
            "mode": mode,
            "payload": payload,
            "already_posted": already,
        }
    expected = approval_token(payload, key) if key else digest
    if not hmac.compare_digest(str(approve), expected):
        raise BridgeError(
            "approval does not match this message; re-run without --approve "
            "and review the payload again"
        )
    if key is None and not confirm(payload["text"]):
        raise BridgeError(
            "not confirmed: sending needs a yes at a terminal, or a token from a reviewer "
            f"holding {APPROVAL_KEY_ENV} (see `token --help`)"
        )
    if already and not allow_repost:
        raise BridgeError(f"this exact message was posted at {already}; pass --allow-repost")
    status = sender(webhook_url(env_name), json.dumps(payload).encode())
    if not 200 <= status < 300:
        raise BridgeError(f"Slack returned HTTP {status}")
    state["posted"][digest] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    save_state(state, state_file)
    return {"sent": True, "digest": digest, "status": status}


def parse_reply(text: str) -> tuple[str | None, str]:
    """('approve' | 'reject' | 'changes' | None, remaining note) from a reviewer's reply."""
    cleaned = re.sub(r"<@[^>]+>", "", text).strip()
    lowered = cleaned.lower()
    for decision in ("changes", "approve", "reject"):
        for word in sorted(REPLY_WORDS[decision], key=len, reverse=True):
            if re.match(rf"^{re.escape(word)}\b", lowered):
                return decision, cleaned[len(word) :].lstrip(" ,:-.").strip()
    return None, cleaned


def _read_text(args: argparse.Namespace) -> str:
    if args.text is not None:
        return args.text
    if args.file:
        return Path(args.file).read_text(encoding="utf-8")
    return sys.stdin.read()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("post", help="dry run, or send with --approve <digest|token>")
    t = sub.add_parser("token", help=f"reviewer only: HMAC token (needs {APPROVAL_KEY_ENV})")
    for cmd in (p, t):
        src = cmd.add_mutually_exclusive_group()
        src.add_argument("--file")
        src.add_argument("--text")
    p.add_argument("--approve", metavar="DIGEST_OR_TOKEN", default=None)
    p.add_argument("--allow-repost", action="store_true")
    p.add_argument("--webhook-env", default=DEFAULT_WEBHOOK_ENV)
    r = sub.add_parser("parse-reply")
    r.add_argument("reply")
    args = ap.parse_args(argv)

    if args.cmd == "parse-reply":
        decision, note = parse_reply(args.reply)
        print(json.dumps({"decision": decision, "note": note}))
        return 0
    try:
        if args.cmd == "token":
            key = approval_key()
            if key is None:
                raise BridgeError(f"set {APPROVAL_KEY_ENV} (16+ characters) in your own shell")
            payload = build_payload(_read_text(args))
            print(payload["text"] + "\n", file=sys.stderr)
            print(approval_token(payload, key))
            return 0
        result = post(_read_text(args), args.approve, args.allow_repost, args.webhook_env)
    except BridgeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if result["sent"]:
        print(f"posted (HTTP {result['status']}), digest {result['digest']}")
        return 0
    print("DRY RUN: nothing was sent. Payload:\n")
    print(result["payload"]["text"])
    if result["already_posted"]:
        print(f"\nnote: this exact message was already posted at {result['already_posted']}")
    print(f"\nDigest: {result['digest']}")
    if result["mode"] == "key":
        print("To send, a reviewer runs `slack_bridge.py token` on this exact message in their")
        print("own shell and passes the printed token with --approve.")
    else:
        print(f"To send, a person at a terminal re-runs with --approve {result['digest']} and")
        print("answers the prompt. Non-interactive sends are refused.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
