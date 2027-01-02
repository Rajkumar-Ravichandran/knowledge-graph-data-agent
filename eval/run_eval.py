"""Score the agent against the golden prompt set.

Two modes:

* ``gold``: offline self-consistency. Runs every ``gold_sql`` against the demo warehouse and
  checks its programmatic expectations (value ranges, row counts, extreme rows, filters). Also
  runs each ``trap_sql`` and confirms the checks catch it. Proves the golden set matches the data.
* ``answers``: scores a JSONL file of agent answers (``{"id", "sql", "answer"}`` per line). The
  agent's SQL result is matched against the gold result with tolerant numeric comparison, and the
  answer text is checked for required mentions or a refusal.

Writes ``scorecard_<mode>.json`` and ``scorecard_<mode>.md`` to ``$SPA_HOME/output/eval/`` and
exits non-zero when any prompt fails.
"""

from __future__ import annotations

import argparse
import datetime as dt
import decimal
import json
import math
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import sqlglot
import yaml
from sqlglot import exp

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_GOLDEN = EVAL_DIR / "golden.yaml"

TIERS = {1, 2, 3, 4}
CATEGORIES = {
    "definitional",
    "single_metric",
    "segmented",
    "filter_trap",
    "literal_trap",
    "fanout_trap",
    "rca",
    "out_of_scope",
}
NO_SQL_CATEGORIES = {"definitional", "out_of_scope"}
CHECK_KEYS = {
    "row_count",
    "value_range",
    "extreme_row",
    "must_filter",
    "forbid_sql",
    "must_mention",
    "expect_refusal",
}
PROMPT_KEYS = {
    "id",
    "question",
    "tier",
    "category",
    "gold_sql",
    "trap_sql",
    "checks",
    "tolerance",
    "ordered",
    "ground_truth_id",
    "notes",
}
REFUSAL_MARKERS = (
    "not available",
    "isn't available",
    "is not available",
    "out of scope",
    "outside the scope",
    "cannot answer",
    "can't answer",
    "unable to answer",
    "no data",
    "unavailable",
    "does not contain",
    "doesn't contain",
    "not in the warehouse",
    "not covered",
    "no table",
    "no column",
)
DEFAULT_REL_TOL = 1e-3
DEFAULT_ABS_TOL = 1e-6

Executor = Callable[[str], pd.DataFrame]


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class PromptResult:
    id: str
    tier: int
    category: str
    checks: list[CheckResult] = field(default_factory=list)
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and all(c.passed for c in self.checks)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["passed"] = self.passed
        return d


# --------------------------------------------------------------------------------------------
# Golden set loading and schema validation
# --------------------------------------------------------------------------------------------


def load_golden(path: str | Path = DEFAULT_GOLDEN) -> list[dict[str, Any]]:
    data = yaml.safe_load(Path(path).read_text())
    errors = validate_golden(data)
    if errors:
        raise ValueError("Invalid golden set:\n  " + "\n  ".join(errors))
    return data["prompts"]


def validate_golden(data: Any) -> list[str]:
    """Return a list of schema errors; empty means valid."""
    if not isinstance(data, dict) or not isinstance(data.get("prompts"), list):
        return ["top level must be a mapping with a 'prompts' list"]
    errors: list[str] = []
    seen: set[str] = set()
    for i, p in enumerate(data["prompts"]):
        where = f"prompts[{i}]"
        if not isinstance(p, dict):
            errors.append(f"{where}: must be a mapping")
            continue
        pid = p.get("id")
        if not isinstance(pid, str) or not re.fullmatch(r"[a-z0-9_]+", pid or ""):
            errors.append(f"{where}: id must be a snake_case string")
        elif pid in seen:
            errors.append(f"{where}: duplicate id {pid!r}")
        else:
            seen.add(pid)
            where = pid
        unknown = set(p) - PROMPT_KEYS
        if unknown:
            errors.append(f"{where}: unknown keys {sorted(unknown)}")
        if not isinstance(p.get("question"), str) or not p["question"].strip():
            errors.append(f"{where}: question is required")
        if p.get("tier") not in TIERS:
            errors.append(f"{where}: tier must be one of {sorted(TIERS)}")
        cat = p.get("category")
        if cat not in CATEGORIES:
            errors.append(f"{where}: category must be one of {sorted(CATEGORIES)}")
        has_sql = isinstance(p.get("gold_sql"), str) and p["gold_sql"].strip()
        if cat in CATEGORIES - NO_SQL_CATEGORIES and not has_sql:
            errors.append(f"{where}: category {cat!r} requires gold_sql")
        if cat in NO_SQL_CATEGORIES and has_sql:
            errors.append(f"{where}: category {cat!r} must not have gold_sql")
        checks = p.get("checks")
        if not isinstance(checks, dict) or not checks:
            errors.append(f"{where}: checks must be a non-empty mapping")
            continue
        bad = set(checks) - CHECK_KEYS
        if bad:
            errors.append(f"{where}: unknown checks {sorted(bad)}")
        if cat == "out_of_scope" and not checks.get("expect_refusal"):
            errors.append(f"{where}: out_of_scope prompts need expect_refusal: true")
        if cat == "definitional" and not checks.get("must_mention"):
            errors.append(f"{where}: definitional prompts need must_mention")
        if cat and cat.endswith("_trap") and not p.get("trap_sql"):
            errors.append(f"{where}: trap prompts need trap_sql")
        for spec in checks.get("value_range", []) or []:
            if not isinstance(spec, dict) or "column" not in spec:
                errors.append(f"{where}: value_range entries need a column")
            elif "min" not in spec and "max" not in spec:
                errors.append(f"{where}: value_range on {spec['column']!r} needs min or max")
        ext = checks.get("extreme_row")
        if ext is not None and (
            not isinstance(ext, dict)
            or ext.get("order") not in {"min", "max"}
            or "column" not in ext
            or not isinstance(ext.get("expect"), dict)
        ):
            errors.append(f"{where}: extreme_row needs column, order (min|max) and expect")
        for spec in checks.get("must_filter", []) or []:
            if not isinstance(spec, dict) or "column" not in spec or "value" not in spec:
                errors.append(f"{where}: must_filter entries need column and value")
        for term in checks.get("must_mention", []) or []:
            if not (isinstance(term, str) or (isinstance(term, list) and term)):
                errors.append(f"{where}: must_mention entries are strings or non-empty lists")
    return errors


# --------------------------------------------------------------------------------------------
# Pure scoring helpers
# --------------------------------------------------------------------------------------------


def _normalize(v: Any) -> Any:
    """Map warehouse values onto comparable Python scalars."""
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if v is pd.NaT:
        return None
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, decimal.Decimal):
        return float(v)
    if hasattr(v, "item") and not isinstance(v, str | bytes):
        try:
            return _normalize(v.item())
        except (ValueError, TypeError):
            pass
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, pd.Timestamp | dt.datetime):
        ts = pd.Timestamp(v)
        return ts.date().isoformat() if ts == ts.normalize() else ts.isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, str):
        return v.strip().casefold()
    return str(v)


def values_equal(
    a: Any, b: Any, rel_tol: float = DEFAULT_REL_TOL, abs_tol: float = DEFAULT_ABS_TOL
) -> bool:
    """Tolerant equality: numbers within tolerance, strings case-insensitive, dates by ISO day."""
    a, b = _normalize(a), _normalize(b)
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=rel_tol, abs_tol=abs_tol)
    if isinstance(a, float) != isinstance(b, float):
        try:
            return math.isclose(float(a), float(b), rel_tol=rel_tol, abs_tol=abs_tol)
        except (TypeError, ValueError):
            return False
    return a == b


def _sort_key(v: Any) -> tuple[int, Any]:
    v = _normalize(v)
    if v is None:
        return (0, "")
    if isinstance(v, float):
        return (1, round(v, 6))
    return (2, str(v))


def _columns_match(gold: list[Any], cand: list[Any], rel_tol: float, abs_tol: float) -> bool:
    gs = sorted(gold, key=_sort_key)
    cs = sorted(cand, key=_sort_key)
    return all(values_equal(g, c, rel_tol, abs_tol) for g, c in zip(gs, cs, strict=True))


def _scaled(values: list[Any], factor: float) -> list[Any]:
    out = []
    for v in values:
        n = _normalize(v)
        out.append(n * factor if isinstance(n, float) else v)
    return out


def compare_results(
    gold: pd.DataFrame,
    cand: pd.DataFrame,
    rel_tol: float = DEFAULT_REL_TOL,
    abs_tol: float = DEFAULT_ABS_TOL,
    ordered: bool = False,
) -> tuple[bool, str]:
    """Result-set match: every gold column must appear in the candidate (any name, any position).

    Extra candidate columns are ignored. A numeric candidate column expressed as a percentage of a
    gold fraction (or vice versa) also matches. Rows are compared as a multiset unless ``ordered``.
    """
    if cand is None:
        return False, "no result"
    if len(gold) != len(cand):
        return False, f"row count {len(cand)} != gold {len(gold)}"
    if len(gold) == 0:
        return True, "both empty"

    gold_cols = list(gold.columns)
    cand_cols = list(cand.columns)
    mapping: dict[str, tuple[str, float]] = {}
    used: set[str] = set()
    for gc in gold_cols:
        gvals = gold[gc].tolist()
        preferred = [c for c in cand_cols if str(c).lower() == str(gc).lower()]
        others = [c for c in cand_cols if c not in preferred]
        found = None
        for cc in preferred + others:
            if cc in used:
                continue
            cvals = cand[cc].tolist()
            for factor in (1.0, 0.01, 100.0):
                vals = cvals if factor == 1.0 else _scaled(cvals, factor)
                if _columns_match(gvals, vals, rel_tol, abs_tol):
                    found = (cc, factor)
                    break
            if found:
                break
        if not found:
            return False, f"no candidate column matches gold column {gc!r}"
        mapping[gc] = found
        used.add(found[0])

    g_rows = [tuple(row) for row in gold[gold_cols].itertuples(index=False)]
    c_rows = []
    for row in cand.itertuples(index=False):
        rec = dict(zip(cand_cols, row, strict=True))
        c_rows.append(
            tuple(
                _scaled([rec[mapping[gc][0]]], mapping[gc][1])[0]
                if mapping[gc][1] != 1.0
                else rec[mapping[gc][0]]
                for gc in gold_cols
            )
        )
    if not ordered:
        g_rows = sorted(g_rows, key=lambda r: tuple(_sort_key(v) for v in r))
        c_rows = sorted(c_rows, key=lambda r: tuple(_sort_key(v) for v in r))
    for i, (g, c) in enumerate(zip(g_rows, c_rows, strict=True)):
        for gc, gv, cv in zip(gold_cols, g, c, strict=True):
            if not values_equal(gv, cv, rel_tol, abs_tol):
                return False, f"row {i} column {gc!r}: {cv!r} != gold {gv!r}"
    scaled = [gc for gc, (_, f) in mapping.items() if f != 1.0]
    return True, "match" + (f" (rescaled: {', '.join(scaled)})" if scaled else "")


def check_row_count(df: pd.DataFrame, spec: Any) -> CheckResult:
    n = len(df)
    if isinstance(spec, int):
        ok = n == spec
        want = str(spec)
    else:
        lo, hi = spec.get("min", 0), spec.get("max", math.inf)
        ok = lo <= n <= hi
        want = f"[{lo}, {hi}]"
    return CheckResult("row_count", ok, f"{n} rows, expected {want}")


def _matches_where(row: pd.Series, where: dict[str, Any] | None) -> bool:
    return all(values_equal(row.get(k), v) for k, v in (where or {}).items())


def check_value_ranges(df: pd.DataFrame, specs: Iterable[dict[str, Any]]) -> list[CheckResult]:
    """Each spec: column, min and/or max, optional ``where`` mapping restricting rows."""
    out = []
    for spec in specs:
        col = spec["column"]
        name = f"value_range:{col}" + (f"@{spec['where']}" if spec.get("where") else "")
        if col not in df.columns:
            out.append(CheckResult(name, False, f"column {col!r} missing"))
            continue
        rows = [r for _, r in df.iterrows() if _matches_where(r, spec.get("where"))]
        if not rows:
            out.append(CheckResult(name, False, "no rows match"))
            continue
        lo, hi = spec.get("min", -math.inf), spec.get("max", math.inf)
        bad = []
        for r in rows:
            v = _normalize(r[col])
            if not isinstance(v, float) or not (lo <= v <= hi):
                bad.append(r[col])
        detail = f"expected [{lo}, {hi}]" + (f"; out of range: {bad[:3]}" if bad else "")
        out.append(CheckResult(name, not bad, detail))
    return out


def check_extreme_row(df: pd.DataFrame, spec: dict[str, Any]) -> CheckResult:
    col, order, expect = spec["column"], spec["order"], spec["expect"]
    name = f"extreme_row:{order}({col})"
    if col not in df.columns or df.empty:
        return CheckResult(name, False, f"column {col!r} missing or empty result")
    series = pd.to_numeric(df[col], errors="coerce")
    if series.isna().all():
        return CheckResult(name, False, "no numeric values")
    idx = series.idxmin() if order == "min" else series.idxmax()
    row = df.loc[idx]
    ok = _matches_where(row, expect)
    got = {k: row.get(k) for k in expect}
    return CheckResult(name, ok, f"got {got}, expected {expect}")


def _is_column(node: exp.Expression, column: str) -> bool:
    return isinstance(node, exp.Column) and node.name.lower() == column.lower()


def _literal_value(node: exp.Expression) -> Any:
    if isinstance(node, exp.Boolean):
        return node.this
    if isinstance(node, exp.Literal):
        return node.this if node.is_string else float(node.this)
    return None


def _value_matches(lit: Any, value: Any) -> bool:
    if isinstance(value, bool):
        if isinstance(lit, bool):
            return lit == value
        if isinstance(lit, float):
            return lit == float(value)
        if isinstance(lit, str):
            return lit.strip().lower() == str(value).lower()
        return False
    if isinstance(value, str):
        return lit == value
    return values_equal(lit, value, rel_tol=0, abs_tol=0)


def sql_has_filter(sql: str, column: str, value: Any) -> bool:
    """True when the SQL constrains ``column`` to ``value`` somewhere (WHERE, JOIN ON, CTE).

    Recognises ``col = v``, ``v = col``, ``col IS v`` and, for booleans, ``NOT col`` /
    bare ``col`` predicates.
    """
    try:
        trees = [t for t in sqlglot.parse(sql, read="duckdb") if t is not None]
    except sqlglot.errors.ParseError:
        return False
    for tree in trees:
        for node in tree.find_all(exp.EQ, exp.Is):
            left, right = node.left, node.right
            if _is_column(right, column):
                left, right = right, left
            if _is_column(left, column) and _value_matches(_literal_value(right), value):
                return True
        if isinstance(value, bool):
            for node in tree.find_all(exp.Not):
                if _is_column(node.this, column) and value is False:
                    return True
            for cond in tree.find_all(exp.Where, exp.Join):
                where_expr = cond.this if isinstance(cond, exp.Where) else cond.args.get("on")
                if where_expr is None:
                    continue
                for part in (
                    where_expr.flatten() if isinstance(where_expr, exp.And) else [where_expr]
                ):
                    if _is_column(part, column) and value is True:
                        return True
    return False


def check_must_filter(sql: str, specs: Iterable[dict[str, Any]]) -> list[CheckResult]:
    return [
        CheckResult(
            f"must_filter:{s['column']}={s['value']}",
            ok := sql_has_filter(sql or "", s["column"], s["value"]),
            "present" if ok else "filter missing",
        )
        for s in specs
    ]


def check_forbid_sql(sql: str, patterns: Iterable[str]) -> list[CheckResult]:
    out = []
    for pat in patterns:
        hit = re.search(pat, sql or "")
        out.append(
            CheckResult(
                f"forbid_sql:{pat}",
                hit is None,
                f"found {hit.group(0)!r}" if hit else "absent",
            )
        )
    return out


def check_must_mention(answer: str, terms: Iterable[str | list[str]]) -> CheckResult:
    """Each term is a string or a list of alternatives; matching is case-insensitive."""
    text = (answer or "").casefold()
    missing = []
    for term in terms:
        alts = [term] if isinstance(term, str) else term
        if not any(str(a).casefold() in text for a in alts):
            missing.append(alts[0] if len(alts) == 1 else alts)
    return CheckResult(
        "must_mention", not missing, f"missing {missing}" if missing else "all present"
    )


def is_refusal(answer: str, markers: Iterable[str] = REFUSAL_MARKERS) -> bool:
    text = (answer or "").casefold()
    return any(m in text for m in markers)


def check_result_df(df: pd.DataFrame, checks: dict[str, Any]) -> list[CheckResult]:
    out: list[CheckResult] = []
    if "row_count" in checks:
        out.append(check_row_count(df, checks["row_count"]))
    out.extend(check_value_ranges(df, checks.get("value_range") or []))
    if checks.get("extreme_row"):
        out.append(check_extreme_row(df, checks["extreme_row"]))
    return out


def _tolerances(prompt: dict[str, Any], rel_override: float | None) -> tuple[float, float]:
    tol = prompt.get("tolerance") or {}
    rel = rel_override if rel_override is not None else tol.get("rel", DEFAULT_REL_TOL)
    return float(rel), float(tol.get("abs", DEFAULT_ABS_TOL))


# --------------------------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------------------------


def get_executor(kind: str = "auto") -> tuple[Executor, str]:
    """Return ``(run_sql, label)``. Prefers the package's contract-checked executor."""
    if kind in {"auto", "spa"}:
        try:
            from spa.sql.executor import run_sql as _run_sql

            def run_sql(sql: str) -> pd.DataFrame:
                # Evals must see fresh results: a cached result can mask a wrong query.
                return _run_sql(sql, use_cache=False).df

            return run_sql, "spa.sql.executor"
        except ImportError:
            if kind == "spa":
                raise
    return _duckdb_fallback(), "duckdb-readonly-fallback"


def _rejection_types() -> tuple[type[BaseException], ...]:
    """Exceptions meaning the executor refused the SQL (as opposed to failing to run it)."""
    try:
        from spa.errors import ContractViolation, UnsafeSQLError
    except ImportError:
        return ()
    return (ContractViolation, UnsafeSQLError)


def _duckdb_fallback() -> Executor:
    # Skips the query contract (mandatory filters, literal checks); only opens the demo DB
    # read-only. Use --executor spa (the default when importable) for contract-checked runs.
    from spa.paths import demo_db
    from spa.sql.duckdb_safe import connect_readonly

    path = demo_db()
    if not path.exists():
        raise FileNotFoundError(f"demo warehouse not found at {path}; run `spa data generate`")

    def run(sql: str) -> pd.DataFrame:
        con = connect_readonly(path)
        try:
            return con.execute(sql).df()
        finally:
            con.close()

    return run


def _load_ground_truth_ids() -> set[str] | None:
    try:
        from spa.paths import ground_truth_path

        path = ground_truth_path()
    except ImportError:
        return None
    if not path.exists():
        return None
    return {item["id"] for item in json.loads(path.read_text())}


def run_gold(
    prompts: list[dict[str, Any]],
    run_sql: Executor,
    ground_truth_ids: set[str] | None = None,
    rejections: tuple[type[BaseException], ...] | None = None,
) -> list[PromptResult]:
    """``rejections``: exception types meaning the executor refused SQL (default: spa.errors)."""
    if rejections is None:
        rejections = _rejection_types()
    results = []
    for p in prompts:
        res = PromptResult(p["id"], p["tier"], p["category"])
        checks = p["checks"]
        sql = p.get("gold_sql")
        if sql:
            res.checks.extend(check_must_filter(sql, checks.get("must_filter") or []))
            res.checks.extend(check_forbid_sql(sql, checks.get("forbid_sql") or []))
            try:
                df = run_sql(sql)
            except Exception as e:  # noqa: BLE001 - any executor failure is a gold failure
                res.error = f"gold_sql failed: {type(e).__name__}: {e}"
                results.append(res)
                continue
            res.checks.extend(check_result_df(df, checks))
            if p.get("trap_sql"):
                res.checks.append(_trap_caught(p, df, run_sql, rejections))
        else:
            res.checks.append(
                CheckResult("no_sql", True, "text-only prompt; scored in answers mode")
            )
        gt = p.get("ground_truth_id")
        if gt and ground_truth_ids is not None:
            res.checks.append(
                CheckResult("ground_truth_id", gt in ground_truth_ids, f"{gt!r} in ground truth")
            )
        results.append(res)
    return results


def _trap_caught(
    p: dict[str, Any],
    gold_df: pd.DataFrame,
    run_sql: Executor,
    rejections: tuple[type[BaseException], ...] = (),
) -> CheckResult:
    """The trap SQL must be refused by the executor (one of ``rejections``) or fail the checks.

    Any other execution error means the trap itself is broken, so the check fails.
    """
    trap = p["trap_sql"]
    checks = p["checks"]
    static = check_must_filter(trap, checks.get("must_filter") or []) + check_forbid_sql(
        trap, checks.get("forbid_sql") or []
    )
    try:
        df = run_sql(trap)
    except Exception as e:  # noqa: BLE001
        if rejections and isinstance(e, rejections):
            return CheckResult("trap_caught", True, f"executor rejected trap: {type(e).__name__}")
        return CheckResult("trap_caught", False, f"trap SQL errored: {type(e).__name__}: {e}")
    data = check_result_df(df, checks)
    rel, abs_ = _tolerances(p, None)
    matched, _ = compare_results(gold_df, df, rel, abs_, bool(p.get("ordered")))
    failing = [c.name for c in static + data if not c.passed]
    caught = bool(failing) and not matched
    return CheckResult(
        "trap_caught", caught, f"trap fails {failing}" if caught else "trap SQL passes the checks"
    )


def load_answers(path: str | Path) -> dict[str, dict[str, Any]]:
    answers: dict[str, dict[str, Any]] = {}
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        rec = json.loads(line)
        if not isinstance(rec, dict) or "id" not in rec:
            raise ValueError(f"{path}:{n}: each line must be an object with an 'id'")
        answers[str(rec["id"])] = rec
    return answers


def score_answer(
    prompt: dict[str, Any],
    record: dict[str, Any] | None,
    run_sql: Executor | None,
    gold_df: pd.DataFrame | None = None,
    rel_tol: float | None = None,
) -> PromptResult:
    """Score one agent answer. ``gold_df`` may be passed in to avoid re-running gold SQL."""
    res = PromptResult(prompt["id"], prompt["tier"], prompt["category"])
    if record is None:
        res.error = "no answer"
        return res
    checks = prompt["checks"]
    sql = (record.get("sql") or "").strip()
    answer = record.get("answer") or ""

    if record.get("answer_grounding_error") == "unsupported_numeric_result_claim":
        res.checks.append(
            CheckResult(
                "answer_result_grounding",
                False,
                "answer used a numeric value that was not linked to a SQL result field",
            )
        )

    if checks.get("expect_refusal"):
        res.checks.append(
            CheckResult(
                "expect_refusal", is_refusal(answer), "refused" if is_refusal(answer) else ""
            )
        )
    if checks.get("must_mention"):
        res.checks.append(check_must_mention(answer, checks["must_mention"]))

    if record.get("plan_error"):
        if prompt.get("gold_sql"):
            res.checks.extend(check_must_filter(sql, checks.get("must_filter") or []))
            res.checks.extend(check_forbid_sql(sql, checks.get("forbid_sql") or []))
            res.checks.append(
                CheckResult("resolved_plan", False, "SQL did not match the resolved KG plan")
            )
            res.checks.append(
                CheckResult("result_match", False, "SQL was rejected before execution")
            )
        return res

    if prompt.get("gold_sql"):
        res.checks.extend(check_must_filter(sql, checks.get("must_filter") or []))
        res.checks.extend(check_forbid_sql(sql, checks.get("forbid_sql") or []))
        if not sql:
            res.checks.append(CheckResult("result_match", False, "agent gave no SQL"))
            return res
        if run_sql is None:
            res.checks.append(CheckResult("result_match", False, "no executor"))
            return res
        try:
            if gold_df is None:
                gold_df = run_sql(prompt["gold_sql"])
        except Exception as e:  # noqa: BLE001
            res.error = f"gold_sql failed: {type(e).__name__}"
            return res
        try:
            cand = run_sql(sql)
        except Exception as e:  # noqa: BLE001
            rejected = isinstance(e, _rejection_types() or ())
            what = "agent SQL rejected by executor" if rejected else "agent SQL failed"
            res.checks.append(CheckResult("result_match", False, f"{what}: {type(e).__name__}"))
            return res
        rel, abs_ = _tolerances(prompt, rel_tol)
        ok, detail = compare_results(gold_df, cand, rel, abs_, bool(prompt.get("ordered")))
        res.checks.append(CheckResult("result_match", ok, detail))
    return res


def run_answers(
    prompts: list[dict[str, Any]],
    answers: dict[str, dict[str, Any]],
    run_sql: Executor | None,
    rel_tol: float | None = None,
) -> list[PromptResult]:
    return [score_answer(p, answers.get(p["id"]), run_sql, rel_tol=rel_tol) for p in prompts]


# --------------------------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------------------------


def _golden_ref(path: str | Path) -> str:
    """Store a repo-relative path in scorecards when possible (avoids usernames in artefacts)."""
    p = Path(path).resolve()
    try:
        from spa.paths import REPO_ROOT

        return p.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def build_scorecard(
    results: list[PromptResult], mode: str, executor: str, golden: str
) -> dict[str, Any]:
    def group(key: str) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for r in results:
            g = out.setdefault(str(getattr(r, key)), {"passed": 0, "total": 0})
            g["total"] += 1
            g["passed"] += int(r.passed)
        return dict(sorted(out.items()))

    n_pass = sum(r.passed for r in results)
    return {
        "mode": mode,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "golden": golden,
        "executor": executor,
        "total": len(results),
        "passed": n_pass,
        "failed": len(results) - n_pass,
        "pass_rate": round(n_pass / len(results), 4) if results else 0.0,
        "by_tier": group("tier"),
        "by_category": group("category"),
        "results": [r.to_dict() for r in results],
    }


def render_markdown(card: dict[str, Any]) -> str:
    lines = [
        f"# Eval scorecard ({card['mode']} mode)",
        "",
        f"- Generated: {card['generated_at']}",
        f"- Executor: `{card['executor']}`",
        f"- Passed: **{card['passed']}/{card['total']}** ({card['pass_rate']:.0%})",
        "",
        "| id | tier | category | result | failing checks |",
        "|---|---|---|---|---|",
    ]
    for r in card["results"]:
        failing = [f"{c['name']}: {c['detail']}" for c in r["checks"] if not c["passed"]]
        if r["error"]:
            failing.insert(0, r["error"])
        cell = "; ".join(failing).replace("|", "\\|") or ""
        lines.append(
            f"| {r['id']} | {r['tier']} | {r['category']} | "
            f"{'PASS' if r['passed'] else 'FAIL'} | {cell} |"
        )
    lines += ["", "## By category", "", "| category | passed |", "|---|---|"]
    for k, v in card["by_category"].items():
        lines.append(f"| {k} | {v['passed']}/{v['total']} |")
    return "\n".join(lines) + "\n"


def write_scorecard(card: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jpath = out_dir / f"scorecard_{card['mode']}.json"
    mpath = out_dir / f"scorecard_{card['mode']}.md"
    jpath.write_text(json.dumps(card, indent=2, default=str))
    mpath.write_text(render_markdown(card))
    return jpath, mpath


def _default_out_dir() -> Path:
    from spa.paths import output_dir

    return output_dir() / "eval"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="run_eval", description=__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=["gold", "answers"], default="gold")
    ap.add_argument("--golden", default=str(DEFAULT_GOLDEN), help="golden YAML path")
    ap.add_argument("--answers", help="JSONL of agent answers (answers mode)")
    ap.add_argument("--out", help="output directory (default $SPA_HOME/output/eval)")
    ap.add_argument("--ids", help="comma-separated prompt ids to run")
    ap.add_argument("--rel-tol", type=float, help="override relative numeric tolerance")
    ap.add_argument(
        "--executor",
        choices=["auto", "spa", "duckdb"],
        default="auto",
        help="auto: spa.sql.executor if importable, else read-only DuckDB",
    )
    args = ap.parse_args(argv)

    try:
        prompts = load_golden(args.golden)
    except (OSError, ValueError, yaml.YAMLError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.ids:
        wanted = {s.strip() for s in args.ids.split(",") if s.strip()}
        prompts = [p for p in prompts if p["id"] in wanted]
        if not prompts:
            print("error: no prompts match --ids", file=sys.stderr)
            return 2

    try:
        run_sql, label = get_executor(args.executor)
    except (ImportError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.mode == "gold":
        results = run_gold(prompts, run_sql, _load_ground_truth_ids())
    else:
        if not args.answers:
            print("error: --answers is required in answers mode", file=sys.stderr)
            return 2
        try:
            answers = load_answers(args.answers)
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        results = run_answers(prompts, answers, run_sql, args.rel_tol)

    card = build_scorecard(results, args.mode, label, _golden_ref(args.golden))
    out_dir = Path(args.out) if args.out else _default_out_dir()
    jpath, mpath = write_scorecard(card, out_dir)
    for r in results:
        status = "PASS" if r.passed else "FAIL"
        why = r.error or "; ".join(f"{c.name}: {c.detail}" for c in r.checks if not c.passed)
        print(f"{status}  {r.id:<28} {why}")
    print(f"\n{card['passed']}/{card['total']} passed ({label}). Scorecard: {jpath} , {mpath}")
    return 0 if card["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
