"""Deterministic synthetic support-operations warehouse ("Acme Support") with planted anomalies.

The anomalies are written to a separate ground-truth file next to the database, never into it, so
an agent querying the warehouse cannot read the answer key.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

START = pd.Timestamp("2025-01-01")
END = pd.Timestamp("2025-12-31")

REGIONS = ["NA", "EMEA", "APAC", "LATAM"]
REGION_P = [0.45, 0.30, 0.15, 0.10]
PLAN_TIERS = ["basic", "pro", "enterprise"]
PLAN_P = [0.60, 0.30, 0.10]
TEAMS = ["tier1", "tier2", "billing"]
TEAM_P = [0.60, 0.25, 0.15]
VENDORS = ["inhouse", "partner_a", "partner_b"]
VENDOR_P = [0.50, 0.30, 0.20]
CHANNELS = ["phone", "chat", "email"]
TOPICS = ["billing", "login", "bug", "how_to", "cancel"]
TOPIC_P = np.array([0.25, 0.15, 0.20, 0.30, 0.10])
TOPIC_FCR = {"billing": 0.75, "login": 0.72, "bug": 0.55, "how_to": 0.85, "cancel": 0.60}
CHANNEL_HANDLE_S = {"phone": 600.0, "chat": 420.0, "email": 300.0}

VENDOR_DROP = (pd.Timestamp("2025-08-04"), pd.Timestamp("2025-08-17"))
LOGIN_OUTAGE = (pd.Timestamp("2025-10-06"), pd.Timestamp("2025-10-12"))
SURVEY_GAP = (pd.Timestamp("2025-12-01"), pd.Timestamp("2025-12-03"))

GROUND_TRUTH = [
    {
        "id": "partner_b_chat_fcr_drop",
        "kind": "rate_change",
        "start": "2025-08-04",
        "end": "2025-08-17",
        "metric": "fcr_rate",
        "direction": "down",
        "dimensions": {"vendor": "partner_b", "channel": "chat"},
        "description": "A staffing change at partner_b cut chat first-contact resolution by ~25 points.",
    },
    {
        "id": "login_outage_volume_spike",
        "kind": "volume_spike",
        "start": "2025-10-06",
        "end": "2025-10-12",
        "metric": "contact_volume",
        "direction": "up",
        "dimensions": {"topic": "login"},
        "description": "An authentication outage drove a surge of login contacts across all channels.",
    },
    {
        "id": "chat_mix_shift_aht",
        "kind": "mix_shift",
        "start": "2025-01-01",
        "end": "2025-12-31",
        "metric": "aht_minutes",
        "direction": "down",
        "dimensions": {"channel": "chat"},
        "description": "Chat share grows through the year; AHT falls from mix while per-channel AHT is flat.",
    },
    {
        "id": "survey_pipeline_gap",
        "kind": "data_incident",
        "start": "2025-12-01",
        "end": "2025-12-03",
        "metric": "csat_rate",
        "direction": "missing",
        "dimensions": {},
        "description": "Survey ingestion failed; no survey rows exist for these response dates.",
    },
]


@dataclass(frozen=True)
class Config:
    seed: int = 7
    n_customers: int = 8000
    n_agents: int = 120
    base_daily_contacts: float = 240.0
    survey_rate: float = 0.18
    test_rate: float = 0.005


def _in(
    dates: pd.DatetimeIndex | pd.Series, window: tuple[pd.Timestamp, pd.Timestamp]
) -> np.ndarray:
    d = pd.to_datetime(dates)
    return np.asarray((d >= window[0]) & (d <= window[1]))


def build_tables(cfg: Config | None = None) -> dict[str, pd.DataFrame]:
    cfg = cfg or Config()
    rng = np.random.default_rng(cfg.seed)

    customers = pd.DataFrame(
        {
            "customer_id": np.arange(1, cfg.n_customers + 1),
            "signup_date": pd.Timestamp("2023-01-01")
            + pd.to_timedelta(rng.integers(0, 1095, cfg.n_customers), unit="D"),
            "region": rng.choice(REGIONS, cfg.n_customers, p=REGION_P),
            "plan_tier": rng.choice(PLAN_TIERS, cfg.n_customers, p=PLAN_P),
        }
    )

    agents = pd.DataFrame(
        {
            "agent_id": np.arange(1, cfg.n_agents + 1),
            "team": rng.choice(TEAMS, cfg.n_agents, p=TEAM_P),
            "vendor": rng.choice(VENDORS, cfg.n_agents, p=VENDOR_P),
            "hire_date": pd.Timestamp("2021-01-01")
            + pd.to_timedelta(rng.integers(0, 1600, cfg.n_agents), unit="D"),
        }
    )

    days = pd.date_range(START, END, freq="D")
    dow = days.day_of_week.to_numpy()
    doy = days.day_of_year.to_numpy()
    daily_mean = (
        cfg.base_daily_contacts
        * np.where(dow >= 5, 0.55, 1.0)
        * (1 + 0.10 * np.sin(2 * np.pi * doy / 365.0))
    )
    counts = rng.poisson(daily_mean)
    dates = np.repeat(days.to_numpy(), counts)
    n = len(dates)
    t = np.repeat((doy - 1) / 364.0, counts)

    chat_p = 0.30 + 0.15 * t
    phone_p = 0.50 - 0.12 * t
    u = rng.random(n)  # email takes the remaining share
    channel = np.where(u < phone_p, "phone", np.where(u < phone_p + chat_p, "chat", "email"))
    topic = rng.choice(TOPICS, n, p=TOPIC_P)

    outage_days = days[_in(days, LOGIN_OUTAGE)]
    extra = rng.poisson(cfg.base_daily_contacts * 0.8, len(outage_days))
    ex_dates = np.repeat(outage_days.to_numpy(), extra)
    ex_n = len(ex_dates)
    ex_channel = rng.choice(CHANNELS, ex_n, p=[0.45, 0.40, 0.15])
    dates = np.concatenate([dates, ex_dates])
    channel = np.concatenate([channel, ex_channel])
    topic = np.concatenate([topic, np.full(ex_n, "login")])
    n = len(dates)

    agent_idx = rng.integers(0, cfg.n_agents, n)
    vendor = agents["vendor"].to_numpy()[agent_idx]

    base_handle = np.vectorize(CHANNEL_HANDLE_S.get)(channel)
    handle = rng.lognormal(np.log(base_handle), 0.35)

    fcr_p = np.vectorize(TOPIC_FCR.get)(topic) - np.where(vendor == "partner_b", 0.05, 0.0)
    drop = _in(dates, VENDOR_DROP) & (vendor == "partner_b") & (channel == "chat")
    fcr_p = np.clip(fcr_p - np.where(drop, 0.25, 0.0), 0.02, 0.98)
    fcr = rng.random(n) < fcr_p
    transferred = rng.random(n) < np.where(fcr, 0.05, 0.50)

    is_test = rng.random(n) < cfg.test_rate
    handle = np.where(is_test, 1.0, handle)

    order = np.argsort(dates, kind="stable")
    contacts = pd.DataFrame(
        {
            "contact_id": np.arange(1, n + 1),
            "customer_id": rng.integers(1, cfg.n_customers + 1, n),
            "agent_id": agents["agent_id"].to_numpy()[agent_idx][order],
            "contact_date": dates[order],
            "channel": channel[order],
            "topic": topic[order],
            "handle_seconds": np.round(handle[order]).astype(int),
            "resolved_first_contact": fcr[order],
            "transferred": transferred[order],
            "is_test": is_test[order],
        }
    )

    real = contacts[~contacts["is_test"]]
    surveyed = real[rng.random(len(real)) < cfg.survey_rate]
    m = len(surveyed)
    fcr_s = surveyed["resolved_first_contact"].to_numpy()
    good = [0.03, 0.04, 0.08, 0.35, 0.50]
    bad = [0.20, 0.20, 0.25, 0.20, 0.15]
    csat = np.where(
        fcr_s, rng.choice(np.arange(1, 6), m, p=good), rng.choice(np.arange(1, 6), m, p=bad)
    )
    nps = np.clip(np.round(csat * 2 - 1 + rng.normal(0, 1.2, m)), 0, 10).astype(int)
    surveys = pd.DataFrame(
        {
            "survey_id": np.arange(1, m + 1),
            "contact_id": surveyed["contact_id"].to_numpy(),
            "response_date": surveyed["contact_date"].to_numpy()
            + pd.to_timedelta(rng.integers(0, 4, m), unit="D").to_numpy(),
            "csat_score": csat,
            "nps_score": nps,
        }
    )
    surveys = surveys[~_in(surveys["response_date"], SURVEY_GAP)].reset_index(drop=True)

    return {
        "customers": customers,
        "agents": agents,
        "contacts": contacts,
        "surveys": surveys,
    }


DATE_COLUMNS = {
    "customers": "signup_date",
    "agents": "hire_date",
    "contacts": "contact_date",
    "surveys": "response_date",
}


def write_warehouse(db_path: str | Path, cfg: Config | None = None) -> dict[str, int]:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in (db_path, db_path.with_suffix(db_path.suffix + ".wal")):
        if stale.exists():
            stale.unlink()
    tables = build_tables(cfg)
    con = duckdb.connect(str(db_path))
    try:
        for name, df in tables.items():
            con.register("_df", df)
            col = DATE_COLUMNS[name]
            con.execute(
                f"CREATE TABLE {name} AS SELECT * REPLACE (CAST({col} AS DATE) AS {col}) FROM _df"
            )
            con.unregister("_df")
    finally:
        con.close()
    db_path.with_name("ground_truth.json").write_text(json.dumps(GROUND_TRUTH, indent=2))
    return {name: len(df) for name, df in tables.items()}
