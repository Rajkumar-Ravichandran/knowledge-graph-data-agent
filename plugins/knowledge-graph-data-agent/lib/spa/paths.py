"""Every location the agent reads or writes. Data and outputs live outside the repo."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
KG_ROOT = Path(os.environ.get("SPA_KG_ROOT", REPO_ROOT / "knowledge_graph"))


def spa_home() -> Path:
    return Path(os.environ.get("SPA_HOME", Path.home() / ".spa"))


def demo_db() -> Path:
    return Path(os.environ.get("SPA_DEMO_DB", spa_home() / "demo" / "acme.duckdb"))


def ground_truth_path() -> Path:
    return demo_db().with_name("ground_truth.json")


def output_dir() -> Path:
    return spa_home() / "output"


def cache_dir() -> Path:
    return spa_home() / "cache"
