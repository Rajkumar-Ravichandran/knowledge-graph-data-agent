import datetime as dt
from pathlib import Path

import pytest

from spa.kg import load_graph, review
from spa.kg.index import index_is_current, render_index, write_index
from spa.kg.loader import FrontmatterError, iter_node_files, parse_markdown
from spa.kg.taxonomy import id_ok, is_node_path, type_for_path
from spa.kg.validate import validate
from spa.registry import build_registry
from tests.conftest import TODAY, write_node


def test_type_comes_from_first_typed_directory():
    assert type_for_path("core/metrics/x.md") == "metric"
    assert type_for_path("domains/billing/metrics/x.md") == "metric"
    assert type_for_path("core/x.md") is None
    assert not is_node_path("_templates/metric.md")
    assert not is_node_path("core/metrics/_template.md")
    assert not is_node_path("INDEX.md")
    assert id_ok("finding", "x-y", "2025-01-01-x-y")
    assert not id_ok("metric", "Bad Id", "Bad Id")


def test_staged_impact_reports_declared_dependents_and_is_advisory(tmp_path):
    import yaml

    from tests.conftest import write_node

    root = tmp_path / "kg"
    metric = write_node(
        root,
        "core/metrics/revenue.md",
        "---\n"
        + yaml.safe_dump(
            {
                "id": "revenue",
                "title": "Revenue",
                "type": "metric",
                "last_verified": "2026-01-01",
                "related": [],
                "table": "orders",
                "numerator": "sum",
                "unit": "dollars",
                "direction": "higher_better",
                "valid_range": [0, 100],
                "date_column": "date",
            },
            sort_keys=False,
        )
        + "---\n\n",
    )
    write_node(
        root,
        "core/tables/orders.md",
        "---\n"
        + yaml.safe_dump(
            {
                "id": "orders",
                "title": "Orders",
                "type": "table",
                "last_verified": "2026-01-01",
                "related": [],
                "full_name": "orders",
                "alias": "o",
                "grain": "order",
                "date_column": "date",
                "columns": ["date"],
            },
            sort_keys=False,
        )
        + "---\n\n",
    )
    write_node(
        root,
        "core/sql-patterns/revenue-query.md",
        "---\n"
        + yaml.safe_dump(
            {
                "id": "revenue_query",
                "title": "Revenue query",
                "type": "sql-pattern",
                "last_verified": "2026-01-01",
                "related": [],
                "queries_tables": ["orders"],
                "computes_metrics": ["revenue"],
            },
            sort_keys=False,
        )
        + "---\n\n",
    )
    meta, body = parse_markdown(metric.read_text())
    meta["numerator"] = "sum net orders"
    review.stage(meta, body, "core/metrics/revenue.md", "update", "clarify formula", root)

    report = review.impact("revenue", root)
    assert report["changed_fields"] == ["numerator"]
    assert report["body_changed"] is False
    assert report["declared_direct_dependents"] == [
        {"node_id": "revenue_query", "node_type": "sql-pattern", "field": "computes_metrics"}
    ]
    assert report["declared_transitive_dependents"] == []
    assert any("No SQL" in warning for warning in report["warnings"])
    assert parse_markdown(metric.read_text())[0]["numerator"] == "sum"


def test_staged_impact_detects_body_only_changes(tmp_path):
    import yaml

    root = tmp_path / "kg"
    write_node(
        root,
        "core/metrics/revenue.md",
        "---\n"
        + yaml.safe_dump(
            {
                "id": "revenue",
                "title": "Revenue",
                "type": "metric",
                "last_verified": "2026-01-01",
                "related": [],
                "table": "orders",
                "numerator": "sum",
                "unit": "dollars",
                "direction": "higher_better",
                "valid_range": [0, 100],
                "date_column": "date",
            },
            sort_keys=False,
        )
        + "---\n\nRevenue means gross order value.\n",
    )
    live_meta, _ = parse_markdown((root / "core/metrics/revenue.md").read_text())
    review.stage(
        live_meta,
        "Revenue means net order value after refunds.",
        "core/metrics/revenue.md",
        "update",
        "Clarify refund treatment",
        root,
    )

    report = review.impact("revenue", root)

    assert report["changed_fields"] == []
    assert report["body_changed"] is True


def test_frontmatter_errors():
    with pytest.raises(FrontmatterError):
        parse_markdown("no frontmatter")
    with pytest.raises(FrontmatterError):
        parse_markdown("---\n: [\n---\nbody")
    meta, body = parse_markdown("---\nid: a\n---\nbody")
    assert meta == {"id": "a"} and body == "body"


@pytest.mark.parametrize(
    "frontmatter",
    [
        "mandatory_filters:\n  - sql: c.is_test = FALSE\n"
        "mandatory_filters:\n  - sql: c.is_test = TRUE\n",
        "metadata:\n  owner: analytics\n  owner: untrusted\n",
    ],
)
def test_frontmatter_rejects_duplicate_mapping_keys(frontmatter):
    with pytest.raises(FrontmatterError, match="duplicate key"):
        parse_markdown(f"---\n{frontmatter}---\nbody")


def test_loader_skips_symlinked_nodes_and_directories(tmp_path):
    from spa.kg.loader import load_graph

    root = tmp_path / "kg"
    metrics = root / "core" / "metrics"
    metrics.mkdir(parents=True)
    regular = metrics / "regular.md"
    regular.write_text("---\nid: regular\ntitle: Regular\n---\ninside\n", encoding="utf-8")

    outside = tmp_path / "outside.md"
    outside.write_text("---\nid: outside\ntitle: Outside\n---\nsecret\n", encoding="utf-8")
    (metrics / "linked.md").symlink_to(outside)

    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    (outside_dir / "through-dir.md").write_text(
        "---\nid: through_dir\ntitle: Through directory\n---\nsecret\n", encoding="utf-8"
    )
    (metrics / "linked-dir").symlink_to(outside_dir, target_is_directory=True)

    assert iter_node_files(root) == [regular]
    graph = load_graph(root)
    assert set(graph.nodes) == {"regular"}
    assert graph.nodes["regular"].body == "inside\n"


def test_loader_does_not_follow_file_replaced_by_symlink(tmp_path, monkeypatch):
    import os

    from spa.kg import loader

    root = tmp_path / "kg"
    metrics = root / "core" / "metrics"
    metrics.mkdir(parents=True)
    node = metrics / "node.md"
    node.write_text("---\nid: node\n---\ninside\n", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("---\nid: outside\n---\nsecret\n", encoding="utf-8")
    real_open = os.open
    replaced = False

    def replace_with_symlink(path, flags, *args, **kwargs):
        nonlocal replaced
        if path == node.name and kwargs.get("dir_fd") is not None and not replaced:
            replaced = True
            node.unlink()
            node.symlink_to(outside)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(loader.os, "supports_dir_fd", {*os.supports_dir_fd, replace_with_symlink})
    monkeypatch.setattr(loader.os, "open", replace_with_symlink)
    graph = loader.load_graph(root)
    assert replaced
    assert graph.nodes == {}
    assert len(graph.errors) == 1
    assert "without following symlinks" in graph.errors[0][1]


def test_loader_does_not_follow_parent_replaced_by_symlink(tmp_path, monkeypatch):
    import os

    from spa.kg import loader

    root = tmp_path / "kg"
    metrics = root / "core" / "metrics"
    metrics.mkdir(parents=True)
    (metrics / "node.md").write_text("---\nid: node\n---\ninside\n", encoding="utf-8")
    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    (outside_dir / "node.md").write_text("---\nid: outside\n---\nsecret\n", encoding="utf-8")
    real_open = os.open
    replaced = False

    def replace_parent_with_symlink(path, flags, *args, **kwargs):
        nonlocal replaced
        result = real_open(path, flags, *args, **kwargs)
        if path == "metrics" and kwargs.get("dir_fd") is not None and not replaced:
            replaced = True
            metrics.rename(metrics.with_name("metrics-original"))
            metrics.symlink_to(outside_dir, target_is_directory=True)
        return result

    monkeypatch.setattr(
        loader.os, "supports_dir_fd", {*os.supports_dir_fd, replace_parent_with_symlink}
    )
    monkeypatch.setattr(loader.os, "open", replace_parent_with_symlink)
    graph = loader.load_graph(root)
    assert replaced
    assert set(graph.nodes) == {"node"}
    assert graph.nodes["node"].body == "inside\n"


def test_mini_graph_is_valid_strict(mini_kg):
    report = validate(mini_kg)
    assert report.n_nodes == 2
    assert report.ok(strict=True), [str(i) for i in report.issues]


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (("related: [event_count]", "related: [ghost]"), "unknown node `ghost`"),
        (("related: [event_count]", "related: [core/metrics/event_count.md]"), "bare node id"),
        (("alias: e\n", ""), "missing required field `alias`"),
        (("type: table", "type: metric"), "does not match"),
        (("last_verified: " + TODAY, "last_verified: soon"), "YYYY-MM-DD"),
    ],
)
def test_validator_catches_broken_table_nodes(mini_kg, edit, message):
    path = mini_kg / "core/tables/events.md"
    path.write_text(path.read_text().replace(*edit))
    report = validate(mini_kg)
    assert any(message in i.message for i in report.errors()), [str(i) for i in report.issues]


def test_validator_checks_metric_enums_and_ranges(mini_kg):
    path = mini_kg / "core/metrics/event_count.md"
    path.write_text(
        path.read_text()
        .replace("direction: neutral", "direction: sideways")
        .replace("valid_range: [0, 1000000]", "valid_range: [5, 1]")
    )
    msgs = [i.message for i in validate(mini_kg).errors()]
    assert any("sideways" in m for m in msgs) and any("valid_range" in m for m in msgs)


@pytest.mark.parametrize(
    ("date_column", "message"),
    [
        ("e.missing_date", "`date_column` `e.missing_date` is not declared by table `events`"),
        ("x.event_date", "`date_column` alias `x` does not match table `events` alias `e`"),
        ("e..event_date", "`date_column` must be a column name, optionally `alias.column`"),
    ],
)
def test_validator_rejects_invalid_metric_date_column(mini_kg, date_column, message):
    path = mini_kg / "core/metrics/event_count.md"
    path.write_text(
        path.read_text().replace("date_column: e.event_date", f"date_column: {date_column}")
    )

    messages = [issue.message for issue in validate(mini_kg).errors()]

    assert any(message in issue for issue in messages)


def test_validator_rejects_table_date_column_missing_from_declared_columns(mini_kg):
    path = mini_kg / "core/tables/events.md"
    path.write_text(
        path.read_text().replace("date_column: event_date", "date_column: missing_date")
    )

    messages = [issue.message for issue in validate(mini_kg).errors()]

    assert any(
        "`date_column` `missing_date` is not declared by table `events`" in message
        for message in messages
    )


def test_validator_accepts_list_form_column_declarations(mini_kg):
    path = mini_kg / "core/tables/events.md"
    text = path.read_text()
    text = text.replace(
        "columns:\n  event_id: Primary key.\n  event_date: Date.\n  kind: a or b.\n  is_test: QA rows.",
        "columns: [event_id, event_date, kind, is_test]",
    )
    path.write_text(text)

    report = validate(mini_kg)

    assert report.ok(), [str(issue) for issue in report.errors()]


def test_validator_checks_types_of_semantic_references(mini_kg):
    write_node(
        mini_kg,
        "core/sql-patterns/wrong_refs.md",
        f"""---
id: wrong_refs
title: Wrong references
type: sql-pattern
last_verified: {TODAY}
related: []
queries_tables: [event_count]
computes_metrics: [events]
---
""",
    )
    write_node(
        mini_kg,
        "methodology/analysis-patterns/wrong_analysis.md",
        f"""---
id: wrong_analysis
title: Wrong analysis reference
type: analysis-pattern
last_verified: {TODAY}
related: []
analyzes: [events]
---
""",
    )
    write_node(
        mini_kg,
        "log/findings/2026-12-12-wrong_finding.md",
        f"""---
id: wrong_finding
title: Wrong finding references
type: finding
last_verified: {TODAY}
related: []
finding_type: trend
date: {TODAY}
status: active
metrics: [events]
segments: [event_count]
---
""",
    )

    messages = [issue.message for issue in validate(mini_kg).errors()]
    assert any(
        "`queries_tables` reference `event_count` must name a table node" in m for m in messages
    )
    assert any(
        "`computes_metrics` reference `events` must name a metric node" in m for m in messages
    )
    assert any("`analyzes` reference `events` must name a metric node" in m for m in messages)
    assert any("`metrics` reference `events` must name a metric node" in m for m in messages)
    assert any("`segments` reference `event_count` must name a segment node" in m for m in messages)


def test_validator_runs_sql_patterns_through_the_contract(mini_kg):
    write_node(
        mini_kg,
        "core/sql-patterns/bad.md",
        """---
id: bad
title: Bad
type: sql-pattern
last_verified: {TODAY}
related: []
queries_tables: [events]
computes_metrics: [event_count]
---

## SQL

```sql
SELECT COUNT(*) FROM events e
```
""",
    )
    msgs = [i.message for i in validate(mini_kg).errors()]
    assert any("Missing mandatory filter" in m for m in msgs)


def test_validator_uses_configured_bigquery_dialect_for_sql_patterns(mini_kg, monkeypatch):
    table_path = mini_kg / "core/tables/events.md"
    table_path.write_text(
        table_path.read_text().replace("e.is_test = FALSE", "e.`is_test` = FALSE")
    )
    write_node(
        mini_kg,
        "core/sql-patterns/bigquery_pattern.md",
        f"""---
id: bigquery_pattern
title: BigQuery pattern
type: sql-pattern
last_verified: {TODAY}
related: []
queries_tables: [events]
computes_metrics: [event_count]
---

## SQL

```sql
SELECT COUNT(*) FROM `events` AS e WHERE e.`is_test` = FALSE
```
""",
    )
    monkeypatch.setenv("SPA_BACKEND", "bigquery")

    report = validate(mini_kg)
    assert report.ok(strict=True), [str(issue) for issue in report.issues]

    duckdb_report = validate(mini_kg, dialect="duckdb")
    assert any("sql block 1" in issue.message for issue in duckdb_report.errors())


def test_configured_dialect_keeps_sql_pattern_safety_checks(mini_kg, monkeypatch):
    write_node(
        mini_kg,
        "core/sql-patterns/unsafe_postgres.md",
        f"""---
id: unsafe_postgres
title: Unsafe Postgres pattern
type: sql-pattern
last_verified: {TODAY}
related: []
queries_tables: [events]
computes_metrics: [event_count]
---

## SQL

```sql
SELECT pg_read_file('/etc/passwd') FROM events e WHERE e.is_test = FALSE
```
""",
    )
    monkeypatch.setenv("SPA_BACKEND", "postgres")

    report = validate(mini_kg)
    assert any("not read-only" in issue.message for issue in report.errors())


def test_join_key_on_is_rejected_with_explanation(mini_kg):
    path = mini_kg / "core/tables/events.md"
    path.write_text(
        path.read_text().replace(
            "known_literals:", "joins:\n  - table: events\n    on: e.a = e.a\nknown_literals:"
        )
    )
    assert any("not `on`" in i.message for i in validate(mini_kg).errors())


def test_stale_node_fails_only_the_freshness_check(mini_kg):
    path = mini_kg / "core/metrics/event_count.md"
    old = (dt.date.today() - dt.timedelta(days=400)).isoformat()
    path.write_text(path.read_text().replace(TODAY, old))
    report = validate(mini_kg)
    assert report.ok() and report.ok(strict=True)  # a calendar date must not break CI
    assert not report.ok(fail_stale=True)


def test_duplicate_ids_are_errors(mini_kg):
    write_node(
        mini_kg,
        "domains/x/metrics/event_count.md",
        (mini_kg / "core/metrics/event_count.md").read_text(),
    )
    assert any("duplicate id" in i.message for i in validate(mini_kg).errors())


def test_review_round_trip_new_node(mini_kg):
    meta = {
        "id": "event_rate",
        "title": "Event rate",
        "type": "metric",
        "last_verified": TODAY,
        "related": ["events"],
        "table": "events",
        "numerator": "SUM(CASE WHEN e.kind = 'a' THEN 1 ELSE 0 END)",
        "denominator": "COUNT(*)",
        "unit": "rate",
        "direction": "higher_better",
        "valid_range": [0, 1],
        "date_column": "e.event_date",
    }
    body = "## Definition\n\nShare of kind a.\n\n## Caveats\n\n- None.\n"
    draft = review.stage(meta, body, "core/metrics/event_rate.md", "new", "test", mini_kg)
    assert draft.exists()
    [d] = review.list_drafts(mini_kg)
    assert review.check_draft(d, mini_kg) == []
    assert "+id: event_rate" in review.diff("event_rate", mini_kg)
    target = review.approve("event_rate", mini_kg)
    assert target.exists() and not draft.exists()
    assert "staging" not in target.read_text()
    assert validate(mini_kg).ok(strict=True)


def test_approve_recovers_after_node_commit_before_draft_removal(mini_kg, monkeypatch):
    review.stage(
        {
            "id": "interrupted",
            "title": "Interrupted approval",
            "type": "metric",
            "last_verified": TODAY,
            "related": [],
            "table": "events",
            "numerator": "COUNT(*)",
            "unit": "count",
            "direction": "neutral",
            "valid_range": [0, 1000000],
            "date_column": "e.event_date",
        },
        "## Definition\n\nCommitted safely.\n",
        "core/metrics/interrupted.md",
        "new",
        "interruption test",
        mini_kg,
    )
    original_unlink = review._unlink_relative_file
    interrupted = False

    def stop_before_draft_removal(root, relative):
        nonlocal interrupted
        if relative.parts[0] == "_staged" and not interrupted:
            interrupted = True
            raise RuntimeError("simulated process interruption")
        return original_unlink(root, relative)

    monkeypatch.setattr(review, "_unlink_relative_file", stop_before_draft_removal)
    with pytest.raises(RuntimeError, match="simulated process interruption"):
        review.approve("interrupted", mini_kg)

    target = mini_kg / "core/metrics/interrupted.md"
    assert target.is_file()
    assert review.list_drafts(mini_kg)[0].id == "interrupted"

    assert review.approve("interrupted", mini_kg) == target
    assert target.is_file() and review.list_drafts(mini_kg) == []


def test_approve_atomic_replace_failure_preserves_live_node(mini_kg, monkeypatch):
    target = mini_kg / "core/metrics/event_count.md"
    original = target.read_bytes()

    def fail_replace(*args, **kwargs):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(review.os, "rename", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        review._replace_relative_file(mini_kg, Path("core/metrics/event_count.md"), "partial")

    assert target.read_bytes() == original
    assert not list(target.parent.glob(".event_count.md.*.tmp"))


def test_approve_new_node_does_not_overwrite_concurrent_target(mini_kg, monkeypatch):
    review.stage(
        {
            "id": "concurrent_new",
            "title": "Concurrent new node",
            "type": "metric",
            "last_verified": TODAY,
            "related": [],
            "table": "events",
            "numerator": "COUNT(*)",
            "unit": "count",
            "direction": "neutral",
            "valid_range": [0, 1000000],
            "date_column": "e.event_date",
        },
        "## Definition\n\nStaged safely.\n",
        "core/metrics/concurrent_new.md",
        "new",
        "concurrency test",
        mini_kg,
    )
    target = mini_kg / "core/metrics/concurrent_new.md"
    original_replace = review._replace_relative_file

    def create_concurrent_target(root, relative, text, *, exclusive=False):
        target.write_text("Concurrent writer owns this node.\n")
        return original_replace(root, relative, text, exclusive=exclusive)

    monkeypatch.setattr(review, "_replace_relative_file", create_concurrent_target)
    with pytest.raises(FileExistsError):
        review.approve("concurrent_new", mini_kg)

    assert target.read_text() == "Concurrent writer owns this node.\n"
    assert review.list_drafts(mini_kg)[0].id == "concurrent_new"


def test_review_rejects_invalid_and_conflicting_drafts(mini_kg):
    review.stage(
        {"id": "events", "title": "x", "type": "table", "last_verified": TODAY, "related": []},
        "x",
        "core/tables/events.md",
        "new",
        "dup",
        mini_kg,
    )
    [d] = review.list_drafts(mini_kg)
    msgs = [p.message for p in review.check_draft(d, mini_kg)]
    assert any("already exists" in m for m in msgs)
    assert any("missing required field" in m for m in msgs)
    with pytest.raises(ValueError, match="does not validate"):
        review.approve("events", mini_kg)
    rejected = review.reject("events", "duplicate", mini_kg)
    assert "duplicate" in rejected.read_text() and review.list_drafts(mini_kg) == []


def test_staging_never_overwrites_an_existing_draft(mini_kg):
    meta = {
        "id": "proposal",
        "title": "First proposal",
        "type": "metric",
        "last_verified": TODAY,
        "related": [],
    }
    first = review.stage(meta, "First body", "core/metrics/proposal.md", "new", "first", mini_kg)
    original = first.read_bytes()

    with pytest.raises(FileExistsError, match="already staged"):
        review.stage(
            {**meta, "title": "Replacement proposal"},
            "Replacement body",
            "core/metrics/proposal.md",
            "new",
            "replacement",
            mini_kg,
        )
    assert first.read_bytes() == original

    with pytest.raises(FileExistsError, match="already staged"):
        review.stage(
            meta,
            "Different target body",
            "domains/billing/metrics/proposal.md",
            "new",
            "other target",
            mini_kg,
        )
    assert first.read_bytes() == original

    review.reject("proposal", "declined", mini_kg)
    retry = review.stage(
        meta, "Revised body", "core/metrics/proposal.md", "new", "revised", mini_kg
    )
    assert retry.read_text().find("Revised body") >= 0


def test_stage_write_failure_leaves_no_partial_draft(mini_kg, monkeypatch):
    def fail_install(*args, **kwargs):
        raise OSError("simulated draft install failure")

    monkeypatch.setattr(review.os, "link", fail_install)
    with pytest.raises(OSError, match="simulated draft install failure"):
        review.stage(
            {"id": "proposal", "title": "Proposal", "type": "metric", "related": []},
            "draft body",
            "core/metrics/proposal.md",
            "new",
            "test",
            mini_kg,
        )

    staged = mini_kg / "_staged" / "metrics"
    assert not list(staged.glob("*.md"))
    assert not list(staged.glob("*.tmp"))
    assert review.list_drafts(mini_kg) == []


def test_review_refuses_paths_outside_the_graph(mini_kg):
    for target in ("../evil.md", "/tmp/evil.md", "core/../../evil.md"):
        with pytest.raises(ValueError, match="inside the knowledge graph"):
            review.stage({"id": "evil"}, "x", target, "new", "x", mini_kg)
    assert not (mini_kg.parent / "evil.md").exists() and review.list_drafts(mini_kg) == []
    hand_written = mini_kg / "_staged" / "metrics" / "evil.md"
    hand_written.parent.mkdir(parents=True)
    hand_written.write_text(
        f"---\nid: evil\ntype: metric\nstaging:\n  change_type: new\n"
        f"  target_node: ../evil.md\n  evidence: x\n  proposed: {TODAY}\n---\nx\n"
    )
    [d] = review.list_drafts(mini_kg)
    assert any("inside the KG" in p.message for p in review.check_draft(d, mini_kg))
    with pytest.raises(ValueError, match="does not validate"):
        review.approve("evil", mini_kg)
    with pytest.raises(ValueError):
        review.stage({"id": "a"}, "x", "core/metrics/a.md", "rewrite", "x", mini_kg)


def test_review_rejects_symlinked_targets_for_diff_and_approval(mini_kg, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret_target = outside / "escape.md"
    secret_target.write_text("private marker that diff must not read", encoding="utf-8")
    redirect = mini_kg / "core/metrics/redirect"
    redirect.symlink_to(outside, target_is_directory=True)
    meta = {
        "id": "escape",
        "title": "Escape attempt",
        "type": "metric",
        "last_verified": TODAY,
        "related": [],
    }
    review.stage(
        meta,
        "## Definition\n\nTest.\n",
        "core/metrics/redirect/escape.md",
        "new",
        "test symlink boundary",
        mini_kg,
    )

    [draft] = review.list_drafts(mini_kg)
    issues = review.check_draft(draft, mini_kg)
    assert any("symlink" in issue.message for issue in issues)
    with pytest.raises(ValueError, match="symlink"):
        review.diff("escape", mini_kg)
    with pytest.raises(ValueError, match="symlink"):
        review.approve("escape", mini_kg)
    assert secret_target.read_text(encoding="utf-8") == "private marker that diff must not read"
    assert not (mini_kg / "core/metrics/escape.md").exists()


def test_list_drafts_refuses_symlinked_draft(mini_kg, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("private draft contents", encoding="utf-8")
    staged = mini_kg / "_staged" / "metrics"
    staged.mkdir(parents=True)
    (staged / "linked.md").symlink_to(outside)

    with pytest.raises(ValueError, match="staged draft.*symlink"):
        review.list_drafts(mini_kg)
    assert outside.read_text(encoding="utf-8") == "private draft contents"


def test_list_drafts_refuses_symlinked_staged_root(mini_kg, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "draft.md").write_text("private draft contents", encoding="utf-8")
    (mini_kg / "_staged").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="staged directory.*symlink"):
        review.list_drafts(mini_kg)


def test_list_drafts_does_not_follow_symlinked_intermediate_directory(mini_kg, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "draft.md").write_text("private draft contents", encoding="utf-8")
    staged = mini_kg / "_staged"
    staged.mkdir()
    (staged / "metrics").symlink_to(outside, target_is_directory=True)

    assert review.list_drafts(mini_kg) == []
    assert (outside / "draft.md").read_text(encoding="utf-8") == "private draft contents"


def test_approve_write_stays_on_open_directory_during_replacement(mini_kg, tmp_path, monkeypatch):
    review.stage(
        {
            "id": "race_escape",
            "title": "Race escape",
            "type": "metric",
            "last_verified": TODAY,
            "related": [],
            "table": "events",
            "numerator": "COUNT(*)",
            "unit": "count",
            "direction": "neutral",
            "valid_range": [0, 1000000],
            "date_column": "e.event_date",
        },
        "## Definition\n\nSafe.\n",
        "core/metrics/race_escape.md",
        "new",
        "race test",
        mini_kg,
    )
    parent = mini_kg / "core" / "metrics"
    outside = tmp_path / "outside"
    outside.mkdir()
    original_open_dir_at = review._open_dir_at
    replaced = False

    def replace_after_open(root, parts, *, create=False):
        nonlocal replaced
        fd = original_open_dir_at(root, parts, create=create)
        if parts == ("core", "metrics") and not replaced:
            parent.rename(parent.with_name("metrics-opened"))
            parent.symlink_to(outside, target_is_directory=True)
            replaced = True
        return fd

    monkeypatch.setattr(review, "_open_dir_at", replace_after_open)
    review.approve("race_escape", mini_kg)

    assert replaced
    assert not (outside / "race_escape.md").exists()
    assert (parent.with_name("metrics-opened") / "race_escape.md").is_file()


def test_stage_refuses_symlinked_staged_subfolder(mini_kg, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    staged = mini_kg / "_staged"
    staged.mkdir()
    (staged / "metrics").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="staged draft path.*symlink"):
        review.stage(
            {"id": "escape", "title": "Escape", "type": "metric", "related": []},
            "body",
            "core/metrics/escape.md",
            "new",
            "test",
            mini_kg,
        )
    assert list(outside.iterdir()) == []


def test_reject_refuses_symlinked_rejected_folder(mini_kg, tmp_path):
    review.stage(
        {"id": "proposal", "title": "Proposal", "type": "metric", "related": []},
        "body",
        "core/metrics/proposal.md",
        "new",
        "test",
        mini_kg,
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (mini_kg / "_staged" / "_rejected").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="rejected draft path.*symlink"):
        review.reject("proposal", "declined", mini_kg)
    assert list(outside.iterdir()) == []
    assert review.list_drafts(mini_kg)[0].id == "proposal"


def test_deprecating_a_finding_marks_it_superseded(mini_kg):
    write_node(
        mini_kg,
        "log/findings/2026-01-01-f.md",
        f"""---
id: f
title: F
type: finding
last_verified: {TODAY}
related: []
finding_type: trend
date: 2026-01-01
status: active
metrics: [event_count]
---

## Summary

x

## Evidence

y
""",
    )
    meta, body = parse_markdown((mini_kg / "log/findings/2026-01-01-f.md").read_text())
    review.stage(meta, body, "log/findings/2026-01-01-f.md", "deprecate", "replaced", mini_kg)
    out = review.approve("f", mini_kg).read_text()
    assert "status: superseded" in out


def test_pending_index_lists_drafts(mini_kg):
    review.stage(
        {"id": "q", "title": "q", "type": "metric", "last_verified": TODAY, "related": []},
        "x",
        "core/metrics/q.md",
        "new",
        "evidence | with pipe",
        mini_kg,
    )
    text = review.render_pending_index(mini_kg)
    assert "`q`" in text and "evidence \\| with pipe" in text and "| no |" in text


def test_pending_index_without_drafts_has_no_trailing_blank_line(mini_kg):
    text = review.render_pending_index(mini_kg)

    assert text.endswith("0 draft(s).\n")
    assert not text.endswith("\n\n")


def test_committed_pending_index_matches_staged_drafts():
    path = review.pending_index_path()

    assert path.read_text(encoding="utf-8") == review.render_pending_index()


def test_pending_index_keeps_multiline_evidence_in_one_table_row(mini_kg):
    review.stage(
        {"id": "multiline", "title": "Multiline", "type": "metric", "related": []},
        "x",
        "core/metrics/multiline.md",
        "new",
        "trusted note\n| forged | yes |",
        mini_kg,
    )

    draft = review.find_draft("multiline", mini_kg)
    draft.staging["proposed"] = "valid value\n| forged | yes |"
    draft.path.write_text(review.render(draft.meta, draft.body), encoding="utf-8")

    text = review.render_pending_index(mini_kg)

    assert len([line for line in text.splitlines() if line.startswith("|")]) == 3
    assert "trusted note \\| forged \\| yes" in text
    assert "valid value \\| forged \\| yes" in text


def test_index_is_generated_and_detects_staleness(mini_kg):
    assert not index_is_current(mini_kg)
    write_index(mini_kg)
    assert index_is_current(mini_kg)
    assert "`event_count`" in render_index(load_graph(mini_kg))


def test_registry_is_a_view_of_the_nodes(graph):
    reg = build_registry(graph)
    fcr = reg.metric("fcr")
    assert fcr.id == "fcr_rate" and fcr.unit == "rate" and fcr.in_valid_range(0.7)
    assert not fcr.in_valid_range(70)
    assert "c.is_test = FALSE" in reg.tables["contacts"].mandatory_filters
    assert reg.segments["enterprise"].filter == "cu.plan_tier = 'enterprise'"
    assert reg.dimensions["vendor"] == "a.vendor"
    with pytest.raises(KeyError):
        reg.metric("revenue")


def test_review_blocks_duplicate_ids_wrong_paths_and_hidden_targets(mini_kg):
    meta = {
        "id": "event_count",
        "title": "x",
        "type": "metric",
        "last_verified": TODAY,
        "related": [],
    }
    review.stage(meta, "x", "domains/other/metrics/event_count.md", "new", "dup", mini_kg)
    [d] = review.list_drafts(mini_kg)
    assert any("already exists at" in p.message for p in review.check_draft(d, mini_kg))
    review.reject("event_count", "dup", mini_kg)
    review.stage(meta, "x", "domains/other/metrics/event_count.md", "update", "moved", mini_kg)
    [d] = review.list_drafts(mini_kg)
    msgs = [p.message for p in review.check_draft(d, mini_kg)]
    assert any("lives at" in m for m in msgs) or any("does not exist" in m for m in msgs)
    for hidden in ("_templates/metrics/x.md", "_staged/metrics/x.md", "core\\metrics\\x.md"):
        with pytest.raises(ValueError):
            review.stage({"id": "x"}, "x", hidden, "new", "x", mini_kg)


def test_rejections_never_overwrite_each_other(mini_kg):
    for note in ("first", "second"):
        review.stage(
            {"id": "q", "title": "q", "type": "metric", "last_verified": TODAY, "related": []},
            "x",
            "core/metrics/q.md",
            "new",
            note,
            mini_kg,
        )
        review.reject("q", note, mini_kg)
    rejected = sorted((mini_kg / "_staged" / "_rejected").glob("*.md"))
    assert len(rejected) == 2


def test_reject_write_failure_preserves_only_the_staged_draft(mini_kg, monkeypatch):
    review.stage(
        {"id": "q", "title": "q", "type": "metric", "last_verified": TODAY, "related": []},
        "draft body",
        "core/metrics/q.md",
        "new",
        "test",
        mini_kg,
    )
    draft = mini_kg / "_staged" / "metrics" / "q.md"
    original = draft.read_bytes()

    def fail_install(*args, **kwargs):
        raise OSError("simulated archive install failure")

    monkeypatch.setattr(review.os, "link", fail_install)
    with pytest.raises(OSError, match="simulated archive install failure"):
        review.reject("q", "declined", mini_kg)

    assert draft.read_bytes() == original
    rejected = mini_kg / "_staged" / "_rejected"
    assert not list(rejected.glob("*.md"))
    assert not list(rejected.glob("*.tmp"))


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (("direction: neutral", "direction: [neutral]"), "allowed"),
        (("valid_range: [0, 1000000]", "valid_range: [low, high]"), "valid_range"),
    ],
)
def test_validator_survives_odd_types(mini_kg, edit, message):
    path = mini_kg / "core/metrics/event_count.md"
    path.write_text(path.read_text().replace(*edit))
    assert any(message in i.message for i in validate(mini_kg).errors())


def test_two_nodes_for_one_warehouse_table_are_rejected(mini_kg):
    src = (mini_kg / "core/tables/events.md").read_text()
    dup = src.replace("id: events", "id: events_v2").replace(
        "mandatory_filters:\n  - column: is_test\n    sql: e.is_test = FALSE\n", ""
    )
    write_node(mini_kg, "domains/x/tables/events_v2.md", dup)
    msgs = [i.message for i in validate(mini_kg).errors()]
    assert any("documented by several nodes" in m for m in msgs)


def test_deprecated_nodes_are_skipped_by_resolver_and_builder(tmp_path):
    """An approved `deprecate` sets `deprecated: true`; the resolver must stop matching the
    node (and say so) and the builder must refuse it, rather than both ignoring the flag."""
    import shutil

    from spa.errors import ResolutionError
    from spa.kg.resolve import resolve
    from spa.sql.builder import build_metric_sql
    from tests.conftest import FIXTURE_KG

    root = tmp_path / "knowledge_graph"
    shutil.copytree(FIXTURE_KG, root)
    question = "FCR by region in August 2025"
    before = resolve(question, load_graph(root))
    assert before.dimensions == ["region"] and not before.needs_clarification

    target = next(p for p in root.rglob("region.md") if "dimensions" in p.parts)
    rel = target.relative_to(root).as_posix()
    meta, body = parse_markdown(target.read_text())
    review.stage(meta, body, rel, "deprecate", "column dropped upstream", root)
    review.approve("region", root)

    graph = load_graph(root)
    assert graph.get("region").deprecated
    after = resolve(question, graph)
    assert "region" not in after.dimensions
    assert any("`region` is deprecated" in c for c in after.needs_clarification)
    with pytest.raises(ResolutionError, match="deprecated"):
        build_metric_sql(graph, "fcr_rate", "2025-08-01", "2025-08-31", by=["region"])
    build_metric_sql(graph, "fcr_rate", "2025-08-01", "2025-08-31", by=["channel"])


def test_deprecated_definition_does_not_claim_the_term_is_unknown(tmp_path):
    import shutil

    from spa.kg.resolve import resolve
    from tests.conftest import FIXTURE_KG

    root = tmp_path / "knowledge_graph"
    shutil.copytree(FIXTURE_KG, root)
    target = root / "core/metrics/aht_minutes.md"
    rel = target.relative_to(root).as_posix()
    meta, body = parse_markdown(target.read_text())
    review.stage(meta, body, rel, "deprecate", "test resolver behavior", root)
    review.approve("aht_minutes", root)

    result = resolve("What is AHT?", load_graph(root))
    assert result.metrics == []
    assert any("`aht_minutes` is deprecated" in item for item in result.needs_clarification)
    assert not any("no matching definition" in item for item in result.needs_clarification)
