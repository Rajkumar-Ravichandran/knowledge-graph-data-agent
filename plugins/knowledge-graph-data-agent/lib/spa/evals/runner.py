"""Run the golden set. Three suites, all offline:

- resolver: does `spa kg resolve` produce the expected tier, metrics, segments, dimensions,
  filters and window? Scored field by field and as an exact match per question.
- sql: does the agent's SQL return the same result as the hand-written gold SQL? Compared on
  the columns both share, which must include the metric column. Gold SQL runs through the
  query contract too, so a gold query that skips a mandatory filter fails loudly.
- rca: does the deterministic RCA recover each planted anomaly (direction, driver, caveat)?

Plug in your own agent with `spa eval-agent --agent package.module:function`; the function takes
`(question, graph)` and returns SQL or None. The default is `spa.evals.baseline:answer`.
"""

from __future__ import annotations

import datetime as dt
import importlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from spa.kg.loader import Graph, load_graph
from spa.kg.resolve import resolve
from spa.paths import REPO_ROOT, output_dir
from spa.rca import run_rca
from spa.sql.executor import run_sql

GOLDEN = REPO_ROOT / "eval" / "resolver_golden.yaml"
FIELDS = (
    "tier",
    "metrics",
    "segments",
    "dimensions",
    "filters",
    "start",
    "end",
    "compare_start",
    "compare_end",
    "grain",
)
Agent = Callable[[str, Graph], "str | None"]


@dataclass
class SuiteResult:
    name: str
    items: list[dict[str, Any]] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for i in self.items if i["pass"])

    @property
    def score(self) -> float:
        return self.passed / len(self.items) if self.items else 0.0

    def summary(self) -> dict[str, Any]:
        return {
            "suite": self.name,
            "n": len(self.items),
            "passed": self.passed,
            "score": round(self.score, 4),
        }


def load_golden(path: Path = GOLDEN) -> dict[str, list[dict[str, Any]]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_agent(spec: str) -> Agent:
    module, _, func = spec.partition(":")
    return getattr(importlib.import_module(module), func or "answer")


def _same(field_: str, got: Any, want: Any) -> bool:
    if field_ in {"metrics", "segments", "dimensions"}:
        return sorted(got or []) == sorted(want or [])
    if field_ == "filters":
        return dict(got or {}) == dict(want or {})
    return got == want


def run_resolver_suite(graph: Graph, questions: list[dict]) -> SuiteResult:
    res = SuiteResult("resolver")
    for q in questions:
        r = resolve(q["question"], graph).to_dict()
        want = q["expect"]
        checks = {f: _same(f, r.get(f), want[f]) for f in FIELDS if f in want}
        if "unavailable" in want:
            checks["unavailable"] = bool(r["unavailable"]) == bool(want["unavailable"])
        wrong = {f: {"got": r.get(f), "want": want.get(f)} for f, ok in checks.items() if not ok}
        res.items.append({"id": q["id"], "pass": not wrong, "wrong": wrong})
    return res


def _normalize(df: pd.DataFrame, cols: list[str]) -> list[tuple]:
    def cell(v: Any) -> Any:
        if isinstance(v, pd.Timestamp | dt.datetime | dt.date):
            return pd.Timestamp(v).date().isoformat()
        if isinstance(v, bool):
            return v
        try:
            return round(float(v), 6)
        except (TypeError, ValueError):
            pass
        return str(v)

    return sorted(tuple(cell(v) for v in row) for row in df[cols].itertuples(index=False))


def compare_results(agent_df: pd.DataFrame, gold_df: pd.DataFrame, metric: str) -> tuple[bool, str]:
    missing = [c for c in gold_df.columns if c not in agent_df.columns]
    if missing:
        return False, f"agent result is missing gold column(s) {missing}"
    shared = list(gold_df.columns)
    if metric not in shared:
        return False, f"gold result has no `{metric}` column"
    if len(agent_df) != len(gold_df):
        return False, f"{len(agent_df)} rows vs gold {len(gold_df)}"
    ok = _normalize(agent_df, shared) == _normalize(gold_df, shared)
    return ok, "" if ok else f"values differ on {shared}"


def run_sql_suite(graph: Graph, questions: list[dict], agent: Agent) -> SuiteResult:
    res = SuiteResult("sql")
    for q in questions:
        if not q.get("gold_sql"):
            continue
        metric = q["expect"]["metrics"][0]
        item: dict[str, Any] = {"id": q["id"]}
        try:
            gold = run_sql(q["gold_sql"], graph, use_cache=False).df
        except Exception as e:  # a broken gold query is a harness bug: report it, keep going
            res.items.append({**item, "pass": False, "error": f"gold: {type(e).__name__}"})
            continue
        try:
            sql = agent(q["question"], graph)
            if sql is None:
                res.items.append({**item, "pass": False, "error": "agent abstained"})
                continue
            got = run_sql(sql, graph, use_cache=False).df
        except Exception as e:
            res.items.append({**item, "pass": False, "error": f"agent: {type(e).__name__}"})
            continue
        ok, why = compare_results(got, gold, metric)
        res.items.append({**item, "pass": ok, "error": why, "sql": sql})
    return res


def run_rca_suite(graph: Graph, items: list[dict]) -> SuiteResult:
    res = SuiteResult("rca")
    for it in items:
        try:
            r = run_rca(graph, it["metric"], tuple(it["baseline"]), tuple(it["current"]))
        except Exception as e:  # one broken item must not hide the others' results
            res.items.append({"id": it["id"], "pass": False, "error": type(e).__name__})
            continue
        want = it["expect"]
        top = r.cell or (r.drivers[0] if r.drivers else None)
        got_driver = f"{top.dimension}={top.slice}" if top else None
        problems = []
        if "direction" in want and r.direction != want["direction"]:
            problems.append(f"direction {r.direction} != {want['direction']}")
        if "driver" in want and got_driver != want["driver"]:
            problems.append(f"driver {got_driver} != {want['driver']}")
        if "caveat" in want and not any(want["caveat"] in c for c in r.caveats):
            problems.append(f"caveat {want['caveat']} not raised")
        res.items.append(
            {
                "id": it["id"],
                "pass": not problems,
                "error": "; ".join(problems),
                "driver": got_driver,
                "direction": r.direction,
            }
        )
    return res


def run_all(
    suites: tuple[str, ...] = ("resolver", "sql", "rca"),
    agent_spec: str = "spa.evals.baseline:answer",
    golden: Path = GOLDEN,
    write: bool = True,
) -> dict[str, Any]:
    graph = load_graph()
    data = load_golden(golden)
    results: list[SuiteResult] = []
    if "resolver" in suites:
        results.append(run_resolver_suite(graph, data["questions"]))
    if "sql" in suites:
        results.append(run_sql_suite(graph, data["questions"], load_agent(agent_spec)))
    if "rca" in suites:
        results.append(run_rca_suite(graph, data.get("rca", [])))
    report = {
        "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "agent": agent_spec,
        "summary": [r.summary() for r in results],
        "items": {r.name: r.items for r in results},
    }
    if write:
        out = output_dir() / "eval"
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"scorecard-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
        path.write_text(json.dumps(report, indent=2, default=str))
        report["path"] = str(path)
    return report
