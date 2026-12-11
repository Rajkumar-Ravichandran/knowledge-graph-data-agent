"""scripts/slack_bridge.py: dry run by default, approval token gate, secret refusal, idempotency."""

from __future__ import annotations

import pytest
from test_tools_kgfixture import load_script

sb = load_script("slack_bridge")
WEBHOOK = "https://chat.example.com/hooks/placeholder"


class RecordingSender:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def __call__(self, url, data):
        self.calls.append((url, data))
        return self.status


YES = lambda text: True  # noqa: E731 - a person answering "y" at the terminal
NO = lambda text: False  # noqa: E731


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SPA_SLACK_WEBHOOK_URL", WEBHOOK)
    monkeypatch.setenv("SPA_SLACK_ALLOWED_HOSTS", "chat.example.com")
    monkeypatch.setenv("SPA_SLACK_STATE", str(tmp_path / "posted.json"))
    monkeypatch.delenv("SPA_SLACK_APPROVAL_KEY", raising=False)
    return tmp_path


def test_mrkdwn_conversion():
    md = "# Weekly\n\n**FCR** rose. See [doc](https://example.com/d).\n- one\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    out = sb.to_mrkdwn(md)
    assert out.startswith("*Weekly*")
    assert "*FCR* rose" in out and "<https://example.com/d|doc>" in out
    assert "• one" in out
    assert "```\n| a | b |\n| 1 | 2 |\n```" in out


def test_dry_run_never_sends(env):
    sender = RecordingSender()
    result = sb.post("hello", sender=sender)
    assert result["sent"] is False and len(result["digest"]) == 12
    assert result["mode"] == "interactive"
    assert sender.calls == []


def test_wrong_or_stale_approval_is_refused(env):
    sender = RecordingSender()
    digest = sb.post("hello", sender=sender)["digest"]
    with pytest.raises(sb.BridgeError, match="does not match"):
        sb.post("hello, edited", approve=digest, sender=sender, confirm=YES)
    with pytest.raises(sb.BridgeError, match="does not match"):
        sb.post("hello", approve="000000000000", sender=sender, confirm=YES)
    assert sender.calls == []


def test_self_computed_digest_cannot_send_without_a_person(env):
    """An agent can always compute the digest; without a terminal yes it must not send."""
    sender = RecordingSender()
    digest = sb.payload_digest(sb.build_payload("hello"))
    with pytest.raises(sb.BridgeError, match="not confirmed"):
        sb.post("hello", approve=digest, sender=sender, confirm=NO)
    assert sb.tty_confirm("hello") is False  # pytest's stdin is not a terminal
    with pytest.raises(sb.BridgeError, match="not confirmed"):
        sb.post("hello", approve=digest, sender=sender)
    assert sender.calls == []


def test_key_mode_needs_the_reviewers_hmac_token(env, monkeypatch):
    sender = RecordingSender()
    monkeypatch.setenv("SPA_SLACK_APPROVAL_KEY", "reviewer-only-secret-value")
    payload = sb.build_payload("hello")
    digest = sb.payload_digest(payload)
    assert sb.post("hello", sender=sender)["mode"] == "key"
    with pytest.raises(sb.BridgeError, match="does not match"):
        sb.post("hello", approve=digest, sender=sender)  # the digest is not a token
    forged = sb.approval_token(payload, b"guessed-key-guessed-key")
    with pytest.raises(sb.BridgeError, match="does not match"):
        sb.post("hello", approve=forged, sender=sender)
    token = sb.approval_token(payload, b"reviewer-only-secret-value")
    assert sb.post("hello", approve=token, sender=sender, confirm=NO)["sent"] is True
    assert len(sender.calls) == 1


def test_matching_approval_sends_once(env):
    sender = RecordingSender()
    digest = sb.post("hello", sender=sender)["digest"]
    assert sb.post("hello", approve=digest, sender=sender, confirm=YES)["sent"] is True
    assert sender.calls[0][0] == WEBHOOK and b'"text": "hello"' in sender.calls[0][1]
    with pytest.raises(sb.BridgeError, match="already posted|was posted"):
        sb.post("hello", approve=digest, sender=sender, confirm=YES)
    assert sb.post("hello", sender=sender)["already_posted"]
    assert sb.post("hello", approve=digest, allow_repost=True, sender=sender, confirm=YES)["sent"]
    assert len(sender.calls) == 2


def test_refuses_secrets_even_when_approved(env):
    text = "deploy key " + "AKIA" + "ABCDEFGHIJKLMNOP"
    with pytest.raises(sb.BridgeError, match="secret"):
        sb.post(text, approve="anything", sender=RecordingSender(), confirm=YES)


@pytest.mark.parametrize(
    "text",
    [
        "key A K I A " + " ".join("ABCDEFGHIJKLMNOP"),
        "key AKIA\u200bABCDEFGH\u200bIJKLMNOP",
        "x" + "ox" + "b - 1234 - 5678 - abcdefgh",
        "pass" + "word : 'hunter2hunter2'",
        "api key = 9f8e7d6c5b4a3210",
        "API" + '_KEY="9f8e7d6c5b4a3210"',
        "Authorization: Bea" + "rer abcdefghijklmnopqrstuvwxyz012345",
        "t o k e n = a1b2c3d4e5f6a7b8",
        "-----BEGIN RSA PRIVATE" + " KEY-----",
        "\uff21\uff2b\uff29\uff21ABCDEFGHIJKLMNOP",
    ],
)
def test_secret_filter_catches_spacing_and_obfuscation(text):
    assert sb.secret_findings(text), text


@pytest.mark.parametrize(
    "text",
    [
        "Token: the new onboarding flow cut handle time by 12% week over week",
        "FCR rose 3.2 points; the password reset topic fell",
        "See the API key rotation runbook for details",
    ],
)
def test_secret_filter_leaves_ordinary_prose_alone(text):
    assert sb.secret_findings(text) == []


def test_webhook_must_be_set_https_and_an_allowed_host(env, monkeypatch):
    sender = RecordingSender()
    digest = sb.post("hi", sender=sender)["digest"]
    for url, why in [
        ("http://chat.example.com/x", "https"),
        ("https://attacker.example.net/collect", "not allowed"),
        ("https://chat.example.com.attacker.net/x", "not allowed"),
        ("https:" + "/" + "/" + "fixture-user:fixture-password@chat.example.com/x", "credentials"),
        ("https://chat.example.com:8443/x", "port"),
    ]:
        monkeypatch.setenv("SPA_SLACK_WEBHOOK_URL", url)
        with pytest.raises(sb.BridgeError, match=why):
            sb.post("hi", approve=digest, sender=sender, confirm=YES)
    monkeypatch.delenv("SPA_SLACK_ALLOWED_HOSTS")
    monkeypatch.setenv("SPA_SLACK_WEBHOOK_URL", WEBHOOK)
    with pytest.raises(sb.BridgeError, match="hooks.slack.com"):
        sb.post("hi", approve=digest, sender=sender, confirm=YES)
    monkeypatch.delenv("SPA_SLACK_WEBHOOK_URL")
    with pytest.raises(sb.BridgeError, match="SPA_SLACK_WEBHOOK_URL"):
        sb.post("hi", approve=digest, sender=sender, confirm=YES)
    assert sender.calls == []


def test_http_error_is_not_recorded(env):
    sender = RecordingSender(status=500)
    digest = sb.post("hi", sender=sender)["digest"]
    with pytest.raises(sb.BridgeError, match="HTTP 500"):
        sb.post("hi", approve=digest, sender=sender, confirm=YES)
    assert sb.load_state()["posted"] == {}


def test_empty_and_oversized_messages(env):
    with pytest.raises(sb.BridgeError, match="empty"):
        sb.build_payload("   ")
    with pytest.raises(sb.BridgeError, match="limit"):
        sb.build_payload("x" * (sb.MAX_CHARS + 1))


@pytest.mark.parametrize(
    ("reply", "decision", "note"),
    [
        ("<@U123> approve, looks good", "approve", "looks good"),
        ("LGTM", "approve", ""),
        ("reject: wrong table", "reject", "wrong table"),
        ("request changes - add a test", "changes", "add a test"),
        ("not sure yet", None, "not sure yet"),
    ],
)
def test_parse_reply(reply, decision, note):
    assert sb.parse_reply(reply) == (decision, note)


def test_cli_dry_run_prints_token_and_never_posts(env, monkeypatch, capsys):
    monkeypatch.setattr(sb, "http_sender", RecordingSender())
    assert sb.main(["post", "--text", "**hi**"]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "--approve" in out and WEBHOOK not in out
    assert sb.main(["post", "--text", "**hi**", "--approve", "badbadbadbad"]) == 1
    digest = sb.payload_digest(sb.build_payload("**hi**"))
    assert sb.main(["post", "--text", "**hi**", "--approve", digest]) == 1  # no terminal
    assert sb.main(["token", "--text", "**hi**"]) == 1  # no reviewer key
    monkeypatch.setenv("SPA_SLACK_APPROVAL_KEY", "reviewer-only-secret-value")
    capsys.readouterr()
    assert sb.main(["token", "--text", "**hi**"]) == 0
    assert len(capsys.readouterr().out.strip()) == 24
    assert sb.main(["parse-reply", "approve"]) == 0
