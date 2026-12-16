"""Content checks for the live Acme Support knowledge graph.

The schema validator (`spa kg validate`) checks each node's shape. These tests check that the
content holds together: every reference resolves, every directory has a template, every SQL
pattern runs against the demo warehouse, dimension values match the data, staged drafts would
approve cleanly, and TARGETS.md agrees with the metric nodes.
"""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pytest

from spa.kg.loader import Graph, load_graph, parse_markdown
from spa.kg.taxonomy import ROOT_FILES, is_node_path
from spa.paths import KG_ROOT

ROOT = Path(KG_ROOT)
CORE_OWNED = {"core/metrics", "core/tables"}
DOMAINS = (
    "agent-hub",
    "account-health",
    "ai-assist",
    "program-fcr-uplift",
    "partner-channel",
    "proactive-success",
)
REF_FIELDS = (
    "related",
    "queries_tables",
    "computes_metrics",
    "analyzes",
    "affects_metrics",
    "metrics",
    "segments",
    "applicable_metrics",
)
DIRECTION_OK = {"higher_better", "lower_better", "neutral"}


@pytest.fixture(scope="module")
def kg() -> Graph:
    g = load_graph(ROOT)
    assert not g.errors, g.errors
    return g


@pytest.fixture(scope="module")
def con(spa_env):
    c = duckdb.connect(str(spa_env / "demo" / "acme.duckdb"), read_only=True)
    yield c
    c.close()


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


# --- structure ---------------------------------------------------------------------------


def test_validator_passes_strict(kg):
    from spa.kg.validate import validate

    report = validate(ROOT)
    problems = [str(i) for i in report.errors(strict=True)]
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("dialect", ["duckdb", "postgres", "bigquery", "snowflake", "databricks"])
def test_live_graph_validates_for_each_builtin_dialect(dialect):
    """The live graph's SQL must parse and satisfy contracts before any backend is connected."""
    from spa.kg.validate import validate

    report = validate(ROOT, dialect=dialect)
    problems = [str(issue) for issue in report.errors(strict=True)]
    assert not problems, f"{dialect}:\n" + "\n".join(problems)


def test_every_reference_resolves(kg):
    missing = []
    for node in kg.nodes.values():
        for key in REF_FIELDS:
            for ref in node.get(key) or []:
                if str(ref) not in kg.nodes:
                    missing.append(f"{_rel(node.path)}: {key} -> {ref}")
        dim = node.get("dimension")
        if node.type == "dimension-value" and dim is not None:
            target = kg.get(str(dim))
            if target is None or target.type != "dimension":
                missing.append(f"{_rel(node.path)}: dimension -> {dim}")
    assert not missing, "\n".join(missing)


def test_backticked_ids_in_bodies_resolve(kg):
    """`kebab-case` ids quoted in node bodies must exist, so prose links cannot rot."""
    ids = set(kg.nodes)
    bad = []
    for node in kg.nodes.values():
        for token in re.findall(r"`([a-z][a-z0-9]*(?:-[a-z0-9]+)+)`", node.body):
            looks_like_node = token.startswith(
                (
                    "vendor-",
                    "topic-",
                    "channel-",
                    "friction-",
                    "customer-tenure-",
                    "agent-tenure-",
                    "plan-",
                )
            )
            if looks_like_node and token not in ids:
                bad.append(f"{_rel(node.path)}: `{token}`")
    assert not bad, "\n".join(bad)


def test_every_node_directory_has_a_template():
    dirs = {p.parent for p in ROOT.rglob("*.md") if is_node_path(_rel(p))}
    dirs |= {ROOT / "domains", ROOT / "_staged", ROOT / "dimension-values"}
    missing = [
        _rel(d)
        for d in sorted(dirs)
        if _rel(d) not in CORE_OWNED and not (d / "_template.md").exists()
    ]
    assert not missing, f"directories without _template.md: {missing}"


def test_templates_have_frontmatter_or_are_readme_templates():
    for tpl in ROOT.rglob("_template.md"):
        text = tpl.read_text(encoding="utf-8")
        if _rel(tpl) == "domains/_template.md":
            assert "# Domain:" in text
            continue
        meta, _ = parse_markdown(text)
        assert {"id", "title", "type", "last_verified", "related"} <= set(meta), _rel(tpl)


def test_rejected_dir_exists():
    assert (ROOT / "_staged" / "_rejected").is_dir()


@pytest.mark.parametrize("domain", DOMAINS)
def test_domain_readme_routes_to_existing_nodes(kg, domain):
    readme = ROOT / "domains" / domain / "README.md"
    text = readme.read_text(encoding="utf-8")
    for heading in (
        "## What this domain covers",
        "## Route here when",
        "## Do not route here when",
        "## Data availability",
        "## Nodes",
    ):
        assert heading in text, f"{domain}: missing {heading}"
    nodes_section = text.split("## Nodes", 1)[1].split("\n## ", 1)[0]
    listed = re.findall(r"^\| `([a-z0-9_\-]+)` \|", nodes_section, re.M)
    assert listed, f"{domain}: Nodes table is empty"
    on_disk = {n.id for n in kg.nodes.values() if _rel(n.path).startswith(f"domains/{domain}/")}
    assert set(listed) == on_disk, (
        f"{domain}: README lists {sorted(listed)}, disk has {sorted(on_disk)}"
    )


def test_readme_counts_match(kg):
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| [^|]+ \| `([^`]+)` \| (\d+) \|", text, re.M)
    assert rows
    for path, count in rows:
        prefix = path.rstrip("/").replace("/*", "")
        if prefix in CORE_OWNED:
            continue
        actual = sum(1 for n in kg.nodes.values() if _rel(n.path).startswith(prefix + "/"))
        assert actual == int(count), f"README says {count} nodes under {path}, found {actual}"


def test_index_is_current():
    from spa.kg.index import index_is_current

    assert index_is_current(ROOT), "run `spa kg index`"


def test_cited_sources_are_listed(kg):
    listed = set(re.findall(r"`(src-[a-z0-9\-]+)`", (ROOT / "SOURCES.md").read_text()))
    cited = set()
    for p in ROOT.rglob("*.md"):
        if p.name != "SOURCES.md":
            cited |= set(re.findall(r"\b(src-[a-z0-9]+(?:-[a-z0-9]+)*)\b", p.read_text()))
    assert cited <= listed, f"unlisted sources: {sorted(cited - listed)}"


# --- SQL ----------------------------------------------------------------------------------


def _sql_patterns(kg):
    return [n for n in kg.of_type("sql-pattern")]


def test_there_are_sql_patterns_in_core_and_domains(kg):
    rels = [_rel(n.path) for n in _sql_patterns(kg)]
    assert sum(r.startswith("core/") for r in rels) >= 8
    assert sum(r.startswith("domains/") for r in rels) >= 3


def test_sql_patterns_execute_and_pass_contract(kg, con):
    from spa.sql.contract import check_contract

    failures = []
    for node in _sql_patterns(kg):
        for i, sql in enumerate(node.sql_blocks(), 1):
            res = check_contract(sql, kg)
            if res.errors or res.warnings:
                failures.append(f"{node.id}#{i} contract: {res.errors + res.warnings}")
                continue
            try:
                df = con.execute(sql).df()
            except duckdb.Error as e:
                failures.append(f"{node.id}#{i} failed: {e}")
                continue
            if df.empty:
                failures.append(f"{node.id}#{i} returned no rows")
            if set(node.get("queries_tables")) != set(res.tables):
                failures.append(
                    f"{node.id}: queries_tables {node.get('queries_tables')} "
                    f"!= tables in SQL {res.tables}"
                )
    assert not failures, "\n".join(failures)


def test_segment_filters_execute(kg, con):
    for seg in kg.of_type("segment"):
        n = con.execute(
            "SELECT COUNT(*) FROM contacts c "
            "JOIN agents a ON c.agent_id = a.agent_id "
            "JOIN customers cu ON c.customer_id = cu.customer_id "
            f"WHERE c.is_test = FALSE AND ({seg.get('filter')})"
        ).fetchone()[0]
        assert n > 0, seg.id


def test_dimension_values_match_the_data(kg, con):
    base = (
        "FROM contacts c JOIN agents a ON c.agent_id = a.agent_id "
        "JOIN customers cu ON c.customer_id = cu.customer_id WHERE c.is_test = FALSE"
    )
    survey_base = "FROM surveys s"
    problems = []
    for node in kg.of_type("dimension-value"):
        pred = node.get("predicate")
        if node.get("available") is False:
            if pred or node.get("table"):
                problems.append(f"{node.id}: unavailable value must not carry table/predicate")
            continue
        if not pred:
            problems.append(f"{node.id}: available value needs a predicate")
            continue
        frm = survey_base + " WHERE TRUE" if node.get("table") == "surveys" else base
        total, hits = con.execute(
            f"SELECT COUNT(*), SUM(CASE WHEN {pred} THEN 1 ELSE 0 END) {frm}"
        ).fetchone()
        if not hits:
            problems.append(f"{node.id}: predicate selects no rows")
        share = node.get("share")
        if share is not None and abs(hits / total - float(share)) > 0.02:
            problems.append(f"{node.id}: share {share} but data has {hits / total:.3f}")
    assert not problems, "\n".join(problems)


def test_dimension_value_groups_have_three_to_six_nodes(kg):
    groups: dict[str, int] = {}
    for node in kg.of_type("dimension-value"):
        group = node.path.parent.name
        assert node.get("group") == group, f"{node.id}: group must equal its directory"
        groups[group] = groups.get(group, 0) + 1
    assert len(groups) >= 9
    assert all(3 <= n <= 6 for n in groups.values()), groups


def test_glossary_lexicon_nodes_are_inert(kg):
    """Glossary-style lexicon nodes carry no aliases, so the resolver never acts on them."""
    from spa.kg.resolve import resolve

    for node_id in ("acme-glossary", "acronym-collisions"):
        assert not kg.require(node_id, "lexicon").get("aliases")
    res = resolve("What was FCR by channel in Q3 2025?", kg)
    assert res.unavailable == []
    assert res.metrics == ["fcr_rate"]
    assert res.dimensions == ["channel"]


@pytest.mark.parametrize("phrase", ["across 2025", "throughout 2025", "over 2025"])
def test_resolver_extracts_year_from_common_period_phrases(kg, phrase):
    from spa.kg.resolve import resolve

    result = resolve(f"What was AHT {phrase}?", kg)

    assert result.metrics == ["aht_minutes"]
    assert (result.start, result.end) == ("2025-01-01", "2025-12-31")
    assert result.needs_clarification == []


def test_resolver_distinguishes_contact_volume_from_distinct_customer_reach(kg):
    from spa.kg.resolve import resolve

    contacts = resolve("How many support contacts did Acme handle in 2025?", kg)
    customers = resolve("How many enterprise-plan customers contacted support in 2025?", kg)

    assert contacts.metrics == ["contact_volume"]
    assert (contacts.start, contacts.end) == ("2025-01-01", "2025-12-31")
    assert customers.metrics == ["customer_reach"]
    assert customers.segments == ["enterprise"]
    assert customers.tables == ["contacts", "customers"]
    assert customers.joins == ["customers cu ON c.customer_id = cu.customer_id"]


# --- staged drafts -----------------------------------------------------------------------


def test_staged_drafts_would_approve():
    from spa.kg.review import check_draft, list_drafts

    drafts = list_drafts(ROOT)
    assert len(drafts) >= 2
    for d in drafts:
        assert d.staging.get("status") == "staged", d.path
        problems = check_draft(d, ROOT)
        assert not problems, "\n".join(str(p) for p in problems)


# --- TARGETS.md ---------------------------------------------------------------------------


def _tables(text: str) -> dict[str, list[list[str]]]:
    """Markdown tables keyed by the nearest preceding `##` heading."""
    out: dict[str, list[list[str]]] = {}
    heading = ""
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
        elif line.startswith("|") and not re.fullmatch(r"\|[\s:\-|]+\|", line.strip()):
            out.setdefault(heading, []).append([c.strip() for c in line.strip("|").split("|")])
    return out


def _num(cell: str) -> float:
    s = cell.replace(",", "").strip()
    return float(s[:-1]) / 100 if s.endswith("%") else float(s)


@pytest.fixture(scope="module")
def targets():
    return _tables((ROOT / "TARGETS.md").read_text(encoding="utf-8"))


def _in_range(kg, metric: str, value: float) -> bool:
    lo, hi = kg.require(metric, "metric").get("valid_range")
    return lo <= value <= hi


def test_targets_directions_match_metric_nodes(kg, targets):
    rows = targets["ITT direction by metric"][1:]
    metrics = {r[0]: r[1] for r in rows}
    assert set(metrics) == {m.id for m in kg.of_type("metric")}
    for metric, direction in metrics.items():
        assert direction in DIRECTION_OK
        assert kg.require(metric, "metric").get("direction") == direction, metric


def test_annual_targets_are_consistent(kg, targets):
    rows = targets["Annual targets by segment"][1:]
    segments = {s.id for s in kg.of_type("segment")} | {"all"}
    annual: dict[tuple[str, str], tuple[float, float]] = {}
    for seg, metric, fy25, fy26 in rows:
        assert seg in segments, seg
        node = kg.require(metric, "metric")
        a, b = _num(fy25), _num(fy26)
        assert _in_range(kg, metric, a) and _in_range(kg, metric, b), (seg, metric)
        if node.get("unit") != "count":
            lo, hi = node.get("typical_range")
            assert lo <= a <= hi and lo <= b <= hi, f"{seg}/{metric} outside typical_range"
        direction = node.get("direction")
        if direction == "higher_better":
            assert b >= a, f"{seg}/{metric}: FY2026 target is easier than FY2025"
        elif direction == "lower_better":
            assert b <= a, f"{seg}/{metric}: FY2026 target is easier than FY2025"
        annual[(seg, metric)] = (a, b)
    for i in (0, 1):
        total = annual[("all", "contact_volume")][i]
        parts = (
            annual[("enterprise", "contact_volume")][i]
            + annual[("self_serve", "contact_volume")][i]
        )
        assert parts == total


@pytest.mark.parametrize("year,col", [("2025", 0), ("2026", 1)])
def test_monthly_glide_paths_match_annual(kg, targets, year, col):
    monthly = targets[f"FY{year} monthly targets (all customers)"]
    header, rows = monthly[0], monthly[1:]
    assert header[1:] == [f"{year}-{m:02d}" for m in range(1, 13)]
    annual = {
        r[1]: _num(r[2 + col]) for r in targets["Annual targets by segment"][1:] if r[0] == "all"
    }
    tolerance = {"rate": 0.001, "minutes": 0.01, "score": 0.1}
    for row in rows:
        metric, values = row[0], [_num(v) for v in row[1:]]
        assert len(values) == 12
        assert all(_in_range(kg, metric, v) for v in values), metric
        unit = kg.require(metric, "metric").get("unit")
        if unit == "count":
            assert sum(values) == annual[metric], metric
        else:
            assert abs(sum(values) / 12 - annual[metric]) <= tolerance[unit], metric


def test_targets_parse_for_business_review():
    br = pytest.importorskip("spa.analytics.business_review")
    t = br.load_targets(ROOT / "TARGETS.md")
    assert [b.color for b in t.bands] == ["green", "amber", "red"]
    assert t.get("fcr_rate", "2025-03") == pytest.approx(0.71)
    assert t.get("aht_minutes", "2026-12") == pytest.approx(8.1)


def test_fy2025_result_table_matches_the_warehouse(con, targets):
    rows = {r[0]: r for r in targets["FY2025 result (for orientation)"][1:]}
    fcr, tr, aht, vol = con.execute(
        "SELECT AVG(CAST(resolved_first_contact AS INT)), AVG(CAST(transferred AS INT)), "
        "SUM(handle_seconds) / 60.0 / COUNT(*), COUNT(*) FROM contacts c "
        "WHERE c.is_test = FALSE AND c.contact_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'"
    ).fetchone()
    csat, nps = con.execute(
        "SELECT AVG(CASE WHEN csat_score >= 4 THEN 1 ELSE 0 END), "
        "100.0 * (AVG(CASE WHEN nps_score >= 9 THEN 1 ELSE 0 END) "
        "- AVG(CASE WHEN nps_score <= 6 THEN 1 ELSE 0 END)) FROM surveys "
        "WHERE response_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'"
    ).fetchone()
    assert _num(rows["fcr_rate"][1]) == pytest.approx(fcr, abs=0.001)
    assert _num(rows["transfer_rate"][1]) == pytest.approx(tr, abs=0.001)
    assert _num(rows["aht_minutes"][1]) == pytest.approx(aht, abs=0.01)
    assert _num(rows["csat_rate"][1]) == pytest.approx(csat, abs=0.001)
    assert _num(rows["nps"][1]) == pytest.approx(nps, abs=0.1)
    assert _num(rows["contact_volume"][1]) == vol


def test_root_files_are_not_nodes():
    for name in ("TARGETS.md", "SOURCES.md", "README.md", "INDEX.md"):
        assert name in ROOT_FILES
        assert (ROOT / name).exists()
