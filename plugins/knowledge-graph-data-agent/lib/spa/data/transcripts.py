"""Synthetic contact transcripts for voice-of-customer (VOC) demos.

Transcripts are generated from the demo warehouse's ``contacts`` table so they agree with it:
same contact ids, dates, channels and topics, and the outcome line reflects whether the
contact was resolved or transferred. Each transcript also carries a ``friction_point`` label
(a finer-grained reason within the topic). The login-outage window in the demo data produces
an "outage" friction point, so trending and friction monitoring have something real to find.

Run separately from the main generator::

    python -m spa.data.transcripts --db ~/.spa/demo/acme.duckdb
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from spa.data.generate import LOGIN_OUTAGE

# topic -> friction point -> (probability, customer phrasings)
FRICTION_POINTS: dict[str, dict[str, tuple[float, list[str]]]] = {
    "billing": {
        "double_charge": (
            0.35,
            [
                "I was charged twice for my subscription this month",
                "there are two identical charges on my card statement",
                "my card got billed two times for the same invoice",
            ],
        ),
        "refund_request": (
            0.25,
            [
                "I would like a refund for the last billing period",
                "can I get my money back for the unused months",
                "I requested a refund last week and have not received it",
            ],
        ),
        "invoice_download": (
            0.20,
            [
                "I cannot download my invoice as a PDF",
                "the invoice page shows an empty document",
                "where do I find past invoices for my accountant",
            ],
        ),
        "price_increase": (
            0.20,
            [
                "my renewal price went up without warning",
                "why is my plan more expensive than last year",
                "the new price is much higher than what I signed up for",
            ],
        ),
    },
    "login": {
        "password_reset": (
            0.40,
            [
                "the password reset email never arrives",
                "I reset my password but the link says it expired",
                "I am not getting the reset password email",
            ],
        ),
        "two_factor": (
            0.30,
            [
                "my two-factor verification code is not accepted",
                "I changed phones and lost my authenticator codes",
                "the sms verification code never comes through",
            ],
        ),
        "account_locked": (
            0.30,
            [
                "my account is locked after too many attempts",
                "it says my account has been locked for security reasons",
                "I am locked out of my account and cannot sign in",
            ],
        ),
    },
    "bug": {
        "export_failure": (
            0.30,
            [
                "exporting my report to csv fails with an error",
                "the export button spins forever and nothing downloads",
                "my spreadsheet export is empty",
            ],
        ),
        "sync_stuck": (
            0.25,
            [
                "data sync has been stuck for hours",
                "my bank feed sync is not updating",
                "the sync status shows pending since yesterday",
            ],
        ),
        "crash_on_save": (
            0.25,
            [
                "the app crashes every time I click save",
                "my changes are lost because the page crashes on save",
                "saving a record makes the mobile app close",
            ],
        ),
        "wrong_totals": (
            0.20,
            [
                "the report totals do not match my records",
                "the dashboard numbers are wrong after the update",
                "the summary totals are calculated incorrectly",
            ],
        ),
    },
    "how_to": {
        "user_permissions": (
            0.30,
            [
                "how do I give my colleague access with limited permissions",
                "how can I add a new user and set their role",
                "I need to restrict what a team member can see",
            ],
        ),
        "data_import": (
            0.30,
            [
                "how do I import my customer list from a csv file",
                "what format does the import file need",
                "how can I bring my data over from another tool",
            ],
        ),
        "notifications": (
            0.20,
            [
                "how do I turn off the daily email notifications",
                "where can I configure alert settings",
                "I want to get notified when a payment arrives",
            ],
        ),
        "custom_reports": (
            0.20,
            [
                "how do I build a custom report with my own columns",
                "can I save a report filter for later",
                "how do I schedule a report to be emailed weekly",
            ],
        ),
    },
    "cancel": {
        "too_expensive": (
            0.35,
            [
                "I want to cancel because it is too expensive for us",
                "we cannot afford the subscription any more",
                "the cost is too high so please cancel my plan",
            ],
        ),
        "missing_feature": (
            0.25,
            [
                "I am cancelling because you do not support multi currency",
                "we need a feature your product does not have so we are leaving",
                "the integration we need is missing so I want to cancel",
            ],
        ),
        "switching_provider": (
            0.25,
            [
                "we are moving to another provider please cancel",
                "we found a different tool that suits us better",
                "please close my account we are switching vendors",
            ],
        ),
        "business_closed": (
            0.15,
            [
                "I am closing my business and need to cancel",
                "our company is shutting down please end the subscription",
                "we no longer operate so please cancel the account",
            ],
        ),
    },
}

OUTAGE_PHRASES = [
    "I cannot sign in at all, the login page shows a server error",
    "nobody on my team can log in today, is the service down",
    "the sign in page keeps timing out with error 503",
    "login is broken for everyone in our office this morning",
]

AGENT_OPENERS = {
    "phone": [
        "Thanks for calling support, how can I help today?",
        "Hi, you are through to support. What can I do for you?",
    ],
    "chat": [
        "Hi there! Thanks for reaching out. How can I help?",
        "Hello, I'm here to help. What's going on?",
    ],
    "email": ["Thank you for contacting support.", "Thanks for your message."],
}
RESOLVED_LINES = [
    "That fixed it, thank you so much.",
    "Great, it works now. Thanks for the help.",
    "Perfect, that solves my problem.",
]
UNRESOLVED_LINES = [
    "It is still not working, I will have to contact you again.",
    "That did not help, the problem is still there.",
    "I am still stuck, please follow up with me.",
]
TRANSFER_LINES = [
    "Let me transfer you to a specialist team who can look into this.",
    "I'm going to pass this to our specialist team.",
]


@dataclass(frozen=True)
class TranscriptConfig:
    """Generation settings.

    Attributes:
        seed: Random seed (generation is deterministic for a given seed and contacts table).
        sample_rate: Share of non-test contacts that get a transcript.
        outage_share: Share of login contacts during the outage window labelled as outage.
    """

    seed: int = 11
    sample_rate: float = 0.15
    outage_share: float = 0.8


def build_transcripts(contacts: pd.DataFrame, cfg: TranscriptConfig | None = None) -> pd.DataFrame:
    """Create transcripts for a sample of ``contacts``.

    ``contacts`` needs ``contact_id``, ``contact_date``, ``channel``, ``topic``,
    ``resolved_first_contact`` and ``transferred`` (``is_test`` rows are skipped if present).

    Returns:
        Frame with ``contact_id``, ``contact_date``, ``channel``, ``topic``,
        ``friction_point``, ``resolved``, ``transferred`` and ``transcript``.
    """
    cfg = cfg or TranscriptConfig()
    rng = np.random.default_rng(cfg.seed)
    df = contacts
    if "is_test" in df.columns:
        df = df[~df["is_test"].astype(bool)]
    df = df[rng.random(len(df)) < cfg.sample_rate].reset_index(drop=True)
    dates = pd.to_datetime(df["contact_date"])
    in_outage = ((dates >= LOGIN_OUTAGE[0]) & (dates <= LOGIN_OUTAGE[1])).to_numpy()

    fps, texts = [], []
    for i, row in enumerate(df.itertuples(index=False)):
        topic = str(row.topic)
        options = FRICTION_POINTS.get(topic)
        if topic == "login" and in_outage[i] and rng.random() < cfg.outage_share:
            fp, customer = "service_outage", str(rng.choice(OUTAGE_PHRASES))
        elif options:
            names = list(options)
            probs = np.array([options[n][0] for n in names])
            fp = str(rng.choice(names, p=probs / probs.sum()))
            customer = str(rng.choice(options[fp][1]))
        else:
            fp, customer = "other", "I have a question about my account"
        channel = str(row.channel)
        opener = str(rng.choice(AGENT_OPENERS.get(channel, AGENT_OPENERS["chat"])))
        lines = [f"Agent: {opener}", f"Customer: Hi, {customer}."]
        lines.append("Agent: I'm sorry about that, let me take a look at your account.")
        if bool(row.transferred):
            lines.append(f"Agent: {rng.choice(TRANSFER_LINES)}")
        outcome = RESOLVED_LINES if bool(row.resolved_first_contact) else UNRESOLVED_LINES
        lines.append(f"Customer: {rng.choice(outcome)}")
        fps.append(fp)
        texts.append("\n".join(lines))

    return pd.DataFrame(
        {
            "contact_id": df["contact_id"].to_numpy(),
            "contact_date": dates.dt.date.to_numpy(),
            "channel": df["channel"].to_numpy(),
            "topic": df["topic"].to_numpy(),
            "friction_point": fps,
            "resolved": df["resolved_first_contact"].astype(bool).to_numpy(),
            "transferred": df["transferred"].astype(bool).to_numpy(),
            "transcript": texts,
        }
    )


def write_transcripts(
    db_path: str | Path, cfg: TranscriptConfig | None = None, table: str = "transcripts"
) -> int:
    """Generate transcripts from ``db_path``'s ``contacts`` table and (re)write ``table``.

    Returns:
        Number of transcripts written.

    Raises:
        FileNotFoundError: If the database does not exist.
        RuntimeError: If it has no ``contacts`` table (generate the demo warehouse first).
    """
    path = Path(db_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; generate the demo warehouse first")
    if not table.isidentifier():
        raise ValueError(f"invalid table name {table!r}")
    con = duckdb.connect(str(path))
    try:
        names = {
            r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()
        }
        if "contacts" not in names:
            raise RuntimeError(f"{path} has no contacts table; generate the demo warehouse first")
        contacts = con.execute(
            "SELECT contact_id, contact_date, channel, topic, resolved_first_contact, "
            "transferred, is_test FROM contacts ORDER BY contact_id"
        ).fetchdf()
        out = build_transcripts(contacts, cfg)
        con.register("_t", out)
        con.execute(
            f"CREATE OR REPLACE TABLE {table} AS "
            "SELECT * REPLACE (CAST(contact_date AS DATE) AS contact_date) FROM _t"
        )
        con.unregister("_t")
    finally:
        con.close()
    return len(out)


def main(argv: list[str] | None = None) -> int:
    from spa.paths import demo_db

    ap = argparse.ArgumentParser(description="Write synthetic VOC transcripts into a DuckDB file.")
    ap.add_argument("--db", default=str(demo_db()), help="DuckDB path with a contacts table")
    ap.add_argument("--seed", type=int, default=TranscriptConfig.seed)
    ap.add_argument("--sample-rate", type=float, default=TranscriptConfig.sample_rate)
    args = ap.parse_args(argv)
    n = write_transcripts(args.db, TranscriptConfig(seed=args.seed, sample_rate=args.sample_rate))
    print(f"wrote {n} transcripts to {args.db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
