"""A small, valid knowledge graph shared by the tools tests, plus helpers to load scripts.

Other `test_tools_*`, `test_mcp*`, `test_crawler*`, `test_slack*` and `test_pr_sweep*` files
import `make_kg` and `load_script` from here.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

TODAY = dt.date(2026, 1, 10)

NODES = {
    "core/tables/tickets.md": """
        ---
        id: tickets
        title: Tickets
        type: table
        last_verified: 2026-01-05
        related: [resolution_rate]
        full_name: tickets
        alias: t
        grain: one row per ticket_id
        date_column: opened_on
        refresh: daily
        columns:
          ticket_id: Primary key.
          opened_on: Date opened.
          channel: phone or chat.
          resolved: TRUE when resolved.
          is_test: QA rows.
          team_id: Owning team.
        mandatory_filters:
          - column: is_test
            sql: t.is_test = FALSE
            reason: QA traffic.
        known_literals:
          channel: [phone, chat]
        joins:
          - table: teams
            condition: t.team_id = tm.team_id
        ---

        ## Purpose

        Ticket facts.

        ## Caveats

        - Channel values are lowercase.
        """,
    "core/tables/teams.md": """
        ---
        id: teams
        title: Teams
        type: table
        last_verified: 2026-01-05
        related: []
        full_name: teams
        alias: tm
        grain: one row per team_id
        date_column: created_on
        columns:
          team_id: Primary key.
          region: Region code.
          created_on: Date created.
        ---

        ## Purpose

        Team dimension.

        ## Caveats

        - None known.
        """,
    "core/metrics/resolution_rate.md": """
        ---
        id: resolution_rate
        title: Resolution rate
        type: metric
        last_verified: 2026-01-05
        related: [tickets]
        aliases: [rr, resolution]
        table: tickets
        numerator: SUM(CASE WHEN t.resolved THEN 1 ELSE 0 END)
        denominator: COUNT(*)
        unit: rate
        direction: higher_better
        valid_range: [0, 1]
        date_column: t.opened_on
        ---

        ## Definition

        Resolved tickets over all tickets.

        ## Caveats

        - Mix of channels moves this a lot.
        """,
    "core/segments/emea.md": """
        ---
        id: emea
        title: EMEA teams
        type: segment
        last_verified: 2026-01-05
        related: []
        table: teams
        filter: tm.region = 'emea'
        ---

        EMEA.
        """,
    "core/dimensions/channel.md": """
        ---
        id: channel
        title: Channel
        type: dimension
        last_verified: 2026-01-05
        related: []
        table: tickets
        column: channel
        values: [phone, chat]
        ---

        Channel.
        """,
    "core/sql-patterns/rate_by_channel.md": """
        ---
        id: rate_by_channel
        title: Resolution rate by channel
        type: sql-pattern
        last_verified: 2026-01-05
        related: []
        queries_tables: [tickets]
        computes_metrics: [resolution_rate]
        ---

        ## SQL

        ```sql
        SELECT t.channel, AVG(CASE WHEN t.resolved THEN 1 ELSE 0 END) AS rate
        FROM tickets t
        WHERE t.is_test = FALSE
        GROUP BY t.channel
        ```
        """,
    "log/data-incidents/2026-01-02-ingest-gap.md": """
        ---
        id: ingest-gap
        title: Ingest gap
        type: data-incident
        last_verified: 2026-01-05
        related: []
        affects_metrics: [resolution_rate]
        start: 2026-01-02
        end: 2026-01-03
        status: open
        ---

        ## Impact

        Missing rows.

        ## Workaround

        Exclude the two days.
        """,
    "log/findings/2025-06-01-old-dip.md": """
        ---
        id: old-dip
        title: Old dip
        type: finding
        last_verified: 2026-01-05
        related: []
        finding_type: trend
        date: 2025-06-01
        status: active
        metrics: [resolution_rate]
        ---

        ## Summary

        Dipped.

        ## Evidence

        Charts.
        """,
    "log/findings/2026-01-08-new-rise.md": """
        ---
        id: new-rise
        title: New rise
        type: finding
        last_verified: 2026-01-08
        related: []
        finding_type: trend
        date: 2026-01-08
        status: active
        metrics: [resolution_rate]
        ---

        ## Summary

        Rose.

        ## Evidence

        Charts.
        """,
}


def make_kg(root: Path) -> Path:
    """Write the fixture KG under `root` and return it."""
    for rel, text in NODES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    (root / "_staged" / "_rejected").mkdir(parents=True, exist_ok=True)
    (root / "_templates").mkdir(exist_ok=True)
    (root / "_templates" / "metric.md").write_text("---\nid: x\n---\n", encoding="utf-8")
    return root


def load_script(name: str):
    """Import scripts/<name>.py as a module."""
    module_name = f"script_{name}"
    if module_name in sys.modules:
        return sys.modules[module_name]
    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[module_name] = module  # dataclasses look their module up while executing
    spec.loader.exec_module(module)
    return module


def test_fixture_kg_is_valid(tmp_path):
    from spa.kg.validate import validate

    report = validate(make_kg(tmp_path / "kg"))
    assert report.n_nodes == len(NODES)
    assert report.ok(), [str(i) for i in report.errors()]
