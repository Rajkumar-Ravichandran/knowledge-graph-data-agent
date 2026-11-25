"""Shared fixtures for the core library tests.

`spa_env` points SPA_HOME at a temporary directory, pins the DuckDB backend and builds the
demo warehouse once per session. `graph` is a frozen copy of the demo knowledge graph
(`tests/fixtures/kg/`), so tests do not break when contributors extend the live graph;
`live_graph` is the real one, for checks that must follow it. `mini_kg` writes a tiny graph
for validation and review tests.
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

# Paths and backends are read from the environment; a developer's own settings (another KG,
# a real warehouse) must not leak into the tests. Scrubbed before any `spa` import.
for _var in (
    "SPA_KG_ROOT",
    "SPA_BACKEND",
    "SPA_WAREHOUSE_CONFIG",
    "SPA_DEMO_DB",
    "SPA_TRACE",
    "SPA_DENYLIST",
):
    os.environ.pop(_var, None)

import pytest  # noqa: E402

from spa.data.generate import write_warehouse  # noqa: E402

FIXTURE_KG = Path(__file__).parent / "fixtures" / "kg"

TODAY = dt.date.today().isoformat()

MINI_NODES = {
    "core/tables/events.md": """---
id: events
title: Events
type: table
last_verified: {today}
related: [event_count]
full_name: events
alias: e
grain: one row per event_id
date_column: event_date
columns:
  event_id: Primary key.
  event_date: Date.
  kind: a or b.
  is_test: QA rows.
mandatory_filters:
  - column: is_test
    sql: e.is_test = FALSE
known_literals:
  kind: [a, b]
---

## Purpose

Events.

## Caveats

- None.
""",
    "core/metrics/event_count.md": """---
id: event_count
title: Event count
type: metric
last_verified: {today}
related: [events]
table: events
numerator: COUNT(*)
unit: count
direction: neutral
valid_range: [0, 1000000]
date_column: e.event_date
---

## Definition

Events.

## Caveats

- None.
""",
}


@pytest.fixture(scope="session")
def spa_env(tmp_path_factory) -> Path:
    home = tmp_path_factory.mktemp("spa_home")
    keys = ("SPA_HOME", "SPA_BACKEND", "SPA_WAREHOUSE_CONFIG")
    old = {k: os.environ.get(k) for k in keys}
    config = home / "warehouse.yaml"
    config.write_text("backend: duckdb\nduckdb:\n  timeout_s: 60\n")
    os.environ.update(SPA_HOME=str(home), SPA_BACKEND="duckdb", SPA_WAREHOUSE_CONFIG=str(config))
    write_warehouse(home / "demo" / "acme.duckdb")
    yield home
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture(scope="session")
def graph(spa_env):
    from spa.kg import load_graph

    return load_graph(FIXTURE_KG)


@pytest.fixture(scope="session")
def live_graph(spa_env):
    from spa.kg import load_graph

    return load_graph()


@pytest.fixture
def mini_kg(tmp_path) -> Path:
    root = tmp_path / "knowledge_graph"
    for rel, text in MINI_NODES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.replace("{today}", TODAY), encoding="utf-8")
    return root


def write_node(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
