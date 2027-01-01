"""Measure the effect of adding a repository skill to the local SQL-agent prompt."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval import run_eval
from spa.evals import local_ollama
from spa.kg.loader import load_graph
from spa.kg.resolve import resolve
from spa.paths import output_dir

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS_ROOT = REPO_ROOT / "skills"
DEFAULT_SKILL = SKILLS_ROOT / "sql" / "SKILL.md"
MAX_SKILL_BYTES = 50_000
MIN_SEEDS_FOR_INTERVAL = 10
MIN_PROMPTS_FOR_INTERVAL = 10
SEED_BOOTSTRAP_RANDOM_SEED = 20261221
PROMPT_SEED_BOOTSTRAP_RANDOM_SEED = 20261222


def load_skill_text(path: str | Path = DEFAULT_SKILL) -> tuple[str, str]:
    """Load one repository skill file without following paths outside ``skills/``."""
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = REPO_ROOT / candidate
    try:
        resolved = candidate.resolve(strict=True)
        skills_root = SKILLS_ROOT.resolve(strict=True)
        relative = resolved.relative_to(skills_root)
    except (OSError, ValueError):
        raise local_ollama.LocalModelError(
            "Skill file must be a readable file inside the repository skills directory."
        ) from None
    if not resolved.is_file() or resolved.name != "SKILL.md":
        raise local_ollama.LocalModelError("Skill file must be named SKILL.md.")
    try:
        content = resolved.read_bytes()
        if len(content) > MAX_SKILL_BYTES:
            raise local_ollama.LocalModelError("Skill file exceeds the 50 KB safety limit.")
        text = content.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise local_ollama.LocalModelError("Skill file must be valid UTF-8 text.") from None
    if not text.strip():
        raise local_ollama.LocalModelError("Skill file is empty.")
    return text, relative.as_posix()


def _write_records(records: list[dict[str, Any]], path: Path) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        "".join(json.dumps(record, ensure_ascii=False, default=str) + "\n" for record in records),
        encoding="utf-8",
    )
    temporary.replace(path)


def _score_variant(
    prompts: list[dict[str, Any]],
    records: list[dict[str, Any]],
    executor,
    executor_label: str,
    model: str,
    golden_path: Path,
    answers_path: Path,
    variant_dir: Path,
) -> dict[str, Any]:
    results = run_eval.run_answers(
        prompts,
        {record["id"]: record for record in records},
        executor,
    )
    card = run_eval.build_scorecard(
        results,
        "answers",
        executor_label,
        run_eval._golden_ref(golden_path),
    )
    card["agent"] = "local-ollama-skill-ablation"
    card["model"] = model
    card["answers_file"] = answers_path.name
    run_eval.write_scorecard(card, variant_dir)
    return card


def _filter_sql_ready_prompts(
    prompts: list[dict[str, Any]], graph
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep only prompts that reach SQL generation, and record resolver exclusions."""
    eligible = []
    excluded = []
    for prompt in prompts:
        resolution = resolve(prompt["question"], graph)
        reasons = [*resolution.needs_clarification, *resolution.unavailable]
        if reasons:
            excluded.append({"id": prompt["id"], "reasons": reasons})
        else:
            eligible.append(prompt)
    return eligible, excluded


def _comparison(
    prompts: list[dict[str, Any]],
    baseline: dict[str, Any],
    with_skill: dict[str, Any],
    skill_name: str,
) -> dict[str, Any]:
    baseline_results = {result["id"]: result for result in baseline["results"]}
    skill_results = {result["id"]: result for result in with_skill["results"]}
    by_category: dict[str, dict[str, int]] = {}
    cases = []
    for prompt in prompts:
        case_id = prompt["id"]
        base_pass = bool(baseline_results[case_id]["passed"])
        skill_pass = bool(skill_results[case_id]["passed"])
        category = prompt["category"]
        group = by_category.setdefault(
            category,
            {
                "cases": 0,
                "baseline_passed": 0,
                "with_skill_passed": 0,
                "wins": 0,
                "losses": 0,
                "ties": 0,
            },
        )
        group["cases"] += 1
        group["baseline_passed"] += int(base_pass)
        group["with_skill_passed"] += int(skill_pass)
        group["wins"] += int(skill_pass and not base_pass)
        group["losses"] += int(base_pass and not skill_pass)
        group["ties"] += int(base_pass == skill_pass)
        cases.append(
            {
                "id": case_id,
                "category": category,
                "baseline_passed": base_pass,
                "with_skill_passed": skill_pass,
                "outcome": "win"
                if skill_pass and not base_pass
                else ("loss" if base_pass and not skill_pass else "tie"),
            }
        )

    total = len(cases)
    baseline_passed = baseline["passed"]
    with_skill_passed = with_skill["passed"]
    return {
        "schema_version": 1,
        "method": "paired local-model run on the same fixed golden SQL prompts",
        "skill": skill_name,
        "model": baseline["model"],
        "cases": total,
        "baseline_passed": baseline_passed,
        "with_skill_passed": with_skill_passed,
        "baseline_pass_rate": baseline_passed / total if total else 0.0,
        "with_skill_pass_rate": with_skill_passed / total if total else 0.0,
        "pass_rate_delta": (with_skill_passed - baseline_passed) / total if total else 0.0,
        "wins": sum(case["outcome"] == "win" for case in cases),
        "losses": sum(case["outcome"] == "loss" for case in cases),
        "ties": sum(case["outcome"] == "tie" for case in cases),
        "by_category": dict(sorted(by_category.items())),
        "case_results": cases,
        "interpretation": (
            "Descriptive result for this fixed prompt set and local model. It does not estimate "
            "performance on other models, skill hosts, or user workloads."
        ),
    }


def _render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Local SQL skill ablation",
        "",
        f"- Model: `{summary['model']}`",
        f"- Skill: `{summary['skill']}`",
        f"- Skill SHA-256: `{summary['skill_sha256']}`",
        f"- Golden SHA-256: `{summary['golden_sha256']}`",
        f"- Model settings: temperature {summary['model_settings']['temperature']}, "
        f"thinking {str(summary['model_settings']['thinking']).lower()}, "
        f"seed {summary['model_settings']['seed']}",
        f"- Prompts: {summary['cases']}",
        f"- Baseline: {summary['baseline_passed']}/{summary['cases']} ({summary['baseline_pass_rate']:.1%})",
        f"- With skill: {summary['with_skill_passed']}/{summary['cases']} ({summary['with_skill_pass_rate']:.1%})",
        f"- Pass-rate change: {summary['pass_rate_delta']:+.1%}",
        f"- Paired outcomes: {summary['wins']} wins, {summary['losses']} losses, {summary['ties']} ties",
        "",
        "## By category",
        "",
        "| Category | Cases | Baseline | With skill | Wins | Losses | Ties |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for category, values in summary["by_category"].items():
        lines.append(
            f"| {category} | {values['cases']} | {values['baseline_passed']} | "
            f"{values['with_skill_passed']} | {values['wins']} | {values['losses']} | {values['ties']} |"
        )
    excluded = summary.get("excluded_prompts", [])
    if excluded:
        lines.extend(["", "## Excluded before SQL generation", ""])
        for item in excluded:
            reasons = "; ".join(item["reasons"])
            lines.append(f"- `{item['id']}`: {reasons}")
    lines.extend(
        [
            "",
            "## Per prompt",
            "",
            "| Prompt | Category | Baseline | With skill | Outcome |",
            "|---|---|---:|---:|---|",
        ]
    )
    for case in summary["case_results"]:
        lines.append(
            f"| `{case['id']}` | {case['category']} | "
            f"{'pass' if case['baseline_passed'] else 'fail'} | "
            f"{'pass' if case['with_skill_passed'] else 'fail'} | {case['outcome']} |"
        )
    lines.extend(["", "## Limits", "", summary["interpretation"], ""])
    return "\n".join(lines)


def _run_single_skill_ablation(
    model: str,
    ids: set[str] | None = None,
    base_url: str = local_ollama.DEFAULT_BASE_URL,
    timeout: float = 120.0,
    golden: Path | None = None,
    skill_path: str | Path = DEFAULT_SKILL,
    out_dir: Path | None = None,
    client=None,
    on_progress: Callable[[int, int, str, str], None] | None = None,
    temperature: float = 0.0,
    seed: int | None = None,
) -> tuple[dict[str, Any], Path]:
    """Compare the existing local SQL prompt with the SQL skill included as data."""
    client = client or local_ollama.OllamaClient(base_url, timeout)
    model_metadata = client.require_installed_model(model)
    golden_path = Path(golden or run_eval.DEFAULT_GOLDEN)
    prompts = run_eval.load_golden(golden_path)
    if ids is not None:
        available = {prompt["id"] for prompt in prompts}
        unknown = ids - available
        if unknown:
            raise local_ollama.LocalModelError("Some requested ids are not in the golden set.")
        prompts = [prompt for prompt in prompts if prompt["id"] in ids]
    prompts = [prompt for prompt in prompts if prompt.get("gold_sql")]
    if not prompts:
        raise local_ollama.LocalModelError("No SQL golden prompts were selected.")
    skill_context, skill_name = load_skill_text(skill_path)
    graph = local_ollama.require_loadable_graph(load_graph())
    prompts, excluded_prompts = _filter_sql_ready_prompts(prompts, graph)
    if not prompts:
        raise local_ollama.LocalModelError(
            "No selected SQL prompts reach SQL generation after knowledge-graph resolution."
        )

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    parent = Path(out_dir) if out_dir else output_dir() / "eval" / "skill-ablation"
    run_dir = parent / stamp
    run_dir.mkdir(parents=True, exist_ok=False)
    variant_dirs = {name: run_dir / name for name in ("baseline", "with-skill")}
    for path in variant_dirs.values():
        path.mkdir()

    executor, executor_label = run_eval.get_executor("spa")
    records: dict[str, list[dict[str, Any]]] = {"baseline": [], "with-skill": []}
    completed = 0
    total = len(prompts) * 2
    for index, prompt in enumerate(prompts):
        order = ("baseline", "with-skill") if index % 2 == 0 else ("with-skill", "baseline")
        for variant in order:
            records[variant].append(
                local_ollama.generate_record(
                    prompt,
                    graph,
                    client,
                    model,
                    variant_dirs[variant],
                    skill_context if variant == "with-skill" else None,
                    temperature=temperature,
                    seed=seed,
                )
            )
            _write_records(records[variant], variant_dirs[variant] / "answers.jsonl")
            completed += 1
            if on_progress is not None:
                on_progress(completed, total, prompt["id"], variant)

    cards: dict[str, dict[str, Any]] = {}
    for variant, variant_records in records.items():
        answers_path = variant_dirs[variant] / "answers.jsonl"
        _write_records(variant_records, answers_path)
        cards[variant] = _score_variant(
            prompts,
            variant_records,
            executor,
            executor_label,
            model,
            golden_path,
            answers_path,
            variant_dirs[variant],
        )

    summary = _comparison(prompts, cards["baseline"], cards["with-skill"], skill_name)
    summary["excluded_prompts"] = excluded_prompts
    summary["model_settings"] = {
        "temperature": temperature,
        "thinking": False,
        "seed": seed if seed is not None else "not set",
    }
    if model_metadata is not None:
        summary["model_metadata"] = model_metadata
    summary["skill_chars"] = len(skill_context)
    summary["run_order"] = "Alternating baseline-first and skill-first by prompt index."
    summary["skill_sha256"] = hashlib.sha256(skill_context.encode("utf-8")).hexdigest()
    summary["golden_sha256"] = hashlib.sha256(golden_path.read_bytes()).hexdigest()
    summary["outputs"] = {
        "baseline_scorecard": "baseline/scorecard_answers.json",
        "baseline_answers": "baseline/answers.jsonl",
        "with_skill_scorecard": "with-skill/scorecard_answers.json",
        "with_skill_answers": "with-skill/answers.jsonl",
    }
    summary["run_id"] = run_dir.name
    (run_dir / "comparison.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (run_dir / "comparison.md").write_text(_render_markdown(summary), encoding="utf-8")
    return summary, run_dir


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] * (1 - position + lower) + ordered[upper] * (position - lower)


def aggregate_replicates(
    summaries: list[dict[str, Any]], *, bootstrap_draws: int = 10_000
) -> dict[str, Any]:
    """Summarize paired run-level effects without treating repeated prompts as independent."""
    if len(summaries) < 2:
        raise ValueError("at least two replicate summaries are required")
    if type(bootstrap_draws) is not int or bootstrap_draws < 100:
        raise ValueError("bootstrap_draws must be an integer of at least 100")
    for summary in summaries:
        if not isinstance(summary, dict):
            raise ValueError("replicate summaries must be objects")
        case_results = summary.get("case_results")
        if not isinstance(case_results, list) or not case_results:
            raise ValueError("replicate summaries need a non-empty case_results list")
        case_ids = [case.get("id") if isinstance(case, dict) else None for case in case_results]
        if any(not isinstance(case_id, str) or not case_id for case_id in case_ids):
            raise ValueError("replicate case results need non-empty string IDs")
        if len(set(case_ids)) != len(case_ids):
            raise ValueError("replicate case result IDs must be unique")
        if type(summary.get("cases")) is not int or summary["cases"] != len(case_results):
            raise ValueError("replicate case count must match case_results")

    reference = summaries[0]
    reference_cases = [case["id"] for case in reference["case_results"]]
    reference_excluded = reference.get("excluded_prompts", [])
    reference_model_settings = reference.get("model_settings", {})
    if not isinstance(reference_model_settings, dict):
        raise ValueError("replicate model_settings must be an object")
    reference_settings = {
        key: value for key, value in reference_model_settings.items() if key != "seed"
    }
    seeds: list[int] = []
    for summary in summaries:
        if any(
            summary.get(key) != reference.get(key)
            for key in (
                "model",
                "model_metadata",
                "skill",
                "skill_sha256",
                "golden_sha256",
                "cases",
                "excluded_prompts",
            )
        ):
            raise ValueError("replicate summaries must use the same model, skill, and prompts")
        if [case["id"] for case in summary["case_results"]] != reference_cases:
            raise ValueError("replicate summaries must contain the same ordered prompt IDs")
        settings = summary.get("model_settings", {})
        if not isinstance(settings, dict):
            raise ValueError("replicate model_settings must be an object")
        if {key: value for key, value in settings.items() if key != "seed"} != reference_settings:
            raise ValueError("replicate summaries must use the same non-seed model settings")
        seed = settings.get("seed")
        if type(seed) is not int:
            raise ValueError("replicate summaries need an integer seed")
        if seed in seeds:
            raise ValueError("replicate seeds must be unique")
        seeds.append(seed)

    run_ids: list[str] = []
    for summary in summaries:
        run_id = summary.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("replicate summaries need a non-empty run_id")
        if run_id in run_ids:
            raise ValueError("replicate run IDs must be unique")
        run_ids.append(run_id)

        rates = (summary.get("baseline_pass_rate"), summary.get("with_skill_pass_rate"))
        delta = summary.get("pass_rate_delta")
        if any(
            isinstance(rate, bool)
            or not isinstance(rate, int | float)
            or not math.isfinite(rate)
            or not 0 <= rate <= 1
            for rate in rates
        ):
            raise ValueError("replicate pass rates must be finite values from 0 to 1")
        if (
            isinstance(delta, bool)
            or not isinstance(delta, int | float)
            or not math.isfinite(delta)
            or not -1 <= delta <= 1
        ):
            raise ValueError("replicate pass-rate changes must be finite values from -1 to 1")
        if not math.isclose(delta, rates[1] - rates[0], rel_tol=0, abs_tol=1e-12):
            raise ValueError("replicate pass-rate change must match the pass-rate difference")

        outcomes = (summary.get("wins"), summary.get("losses"), summary.get("ties"))
        if any(type(count) is not int or count < 0 for count in outcomes):
            raise ValueError("replicate paired outcomes must be non-negative integers")
        if sum(outcomes) != summary["cases"]:
            raise ValueError("replicate paired outcomes must sum to the case count")

        observed_baseline_passed = 0
        observed_skill_passed = 0
        observed_outcomes = {"win": 0, "loss": 0, "tie": 0}
        for case in summary["case_results"]:
            baseline_passed = case.get("baseline_passed")
            skill_passed = case.get("with_skill_passed")
            if type(baseline_passed) is not bool or type(skill_passed) is not bool:
                raise ValueError("replicate case results need boolean pass values")
            observed_baseline_passed += int(baseline_passed)
            observed_skill_passed += int(skill_passed)
            outcome = (
                "win"
                if skill_passed and not baseline_passed
                else "loss"
                if baseline_passed and not skill_passed
                else "tie"
            )
            if case.get("outcome") != outcome:
                raise ValueError("replicate case outcome must match its pass values")
            observed_outcomes[outcome] += 1

        passed_counts = (summary.get("baseline_passed"), summary.get("with_skill_passed"))
        if any(type(count) is not int or count < 0 for count in passed_counts):
            raise ValueError("replicate passed counts must be non-negative integers")
        if passed_counts != (observed_baseline_passed, observed_skill_passed):
            raise ValueError("replicate passed counts must match case results")
        expected_rates = tuple(count / summary["cases"] for count in passed_counts)
        if any(
            not math.isclose(rate, expected, rel_tol=0, abs_tol=1e-12)
            for rate, expected in zip(rates, expected_rates, strict=True)
        ):
            raise ValueError("replicate pass rates must match passed counts")
        outcome_counts = tuple(observed_outcomes[key] for key in ("win", "loss", "tie"))
        if outcomes != outcome_counts:
            raise ValueError("replicate paired outcomes must match case results")
        outcome_delta = (outcomes[0] - outcomes[1]) / summary["cases"]
        if not math.isclose(delta, outcome_delta, rel_tol=0, abs_tol=1e-12):
            raise ValueError("replicate pass-rate change must match paired outcomes")

    deltas = [float(summary["pass_rate_delta"]) for summary in summaries]
    interval = None
    if len(summaries) >= MIN_SEEDS_FOR_INTERVAL:
        rng = random.Random(SEED_BOOTSTRAP_RANDOM_SEED)
        bootstrap_means = [
            sum(rng.choice(deltas) for _ in deltas) / len(deltas) for _ in range(bootstrap_draws)
        ]
        interval = {
            "lower_95": _percentile(bootstrap_means, 0.025),
            "upper_95": _percentile(bootstrap_means, 0.975),
            "method": "percentile bootstrap over seed-level paired pass-rate changes",
            "draws": bootstrap_draws,
            "seed": SEED_BOOTSTRAP_RANDOM_SEED,
            "scope": (
                "Variation across the listed model seeds for this fixed prompt set and model. "
                "This interval does not cover prompt, model, host, or user-workload variation."
            ),
        }
    prompt_seed_interval = None
    if (
        len(summaries) >= MIN_SEEDS_FOR_INTERVAL
        and len(reference_cases) >= MIN_PROMPTS_FOR_INTERVAL
    ):
        case_deltas = [
            [
                int(case["with_skill_passed"]) - int(case["baseline_passed"])
                for case in summary["case_results"]
            ]
            for summary in summaries
        ]
        rng = random.Random(PROMPT_SEED_BOOTSTRAP_RANDOM_SEED)
        bootstrap_means = []
        for _ in range(bootstrap_draws):
            sampled_runs = [rng.randrange(len(summaries)) for _ in summaries]
            sampled_cases = [rng.randrange(len(reference_cases)) for _ in reference_cases]
            bootstrap_means.append(
                sum(case_deltas[run][case] for run in sampled_runs for case in sampled_cases)
                / (len(sampled_runs) * len(sampled_cases))
            )
        prompt_seed_interval = {
            "lower_95": _percentile(bootstrap_means, 0.025),
            "upper_95": _percentile(bootstrap_means, 0.975),
            "method": "two-way percentile bootstrap over prompt IDs and paired run seeds",
            "draws": bootstrap_draws,
            "seed": PROMPT_SEED_BOOTSTRAP_RANDOM_SEED,
            "prompts": len(reference_cases),
            "replicates": len(summaries),
            "scope": (
                "Resampling sensitivity across this fixed prompt set and these model seeds. "
                "Prompt IDs are treated as exchangeable. This does not establish external "
                "validity or represent other models, skill hosts, or user workloads."
            ),
        }
    seed_results = [
        {
            "seed": seed,
            "baseline_pass_rate": float(summary["baseline_pass_rate"]),
            "with_skill_pass_rate": float(summary["with_skill_pass_rate"]),
            "pass_rate_delta": float(summary["pass_rate_delta"]),
            "wins": int(summary["wins"]),
            "losses": int(summary["losses"]),
            "ties": int(summary["ties"]),
        }
        for seed, summary in zip(seeds, summaries, strict=True)
    ]
    return {
        "schema_version": 3,
        "method": "Paired SQL skill ablation with seed-level and prompt-and-seed bootstrap summaries",
        "model": reference["model"],
        "model_metadata": reference.get("model_metadata"),
        "skill": reference["skill"],
        "skill_sha256": reference["skill_sha256"],
        "golden_sha256": reference["golden_sha256"],
        "cases": reference["cases"],
        "excluded_prompts": reference_excluded,
        "replicates": len(summaries),
        "seed_results": seed_results,
        "baseline_pass_rate_mean": sum(row["baseline_pass_rate"] for row in seed_results)
        / len(seed_results),
        "with_skill_pass_rate_mean": sum(row["with_skill_pass_rate"] for row in seed_results)
        / len(seed_results),
        "pass_rate_delta_mean": sum(deltas) / len(deltas),
        "pass_rate_delta_ci_95": interval,
        "prompt_and_seed_bootstrap_ci_95": prompt_seed_interval,
        "paired_wins": sum(row["wins"] for row in seed_results),
        "paired_losses": sum(row["losses"] for row in seed_results),
        "paired_ties": sum(row["ties"] for row in seed_results),
        "runs": [summary["run_id"] for summary in summaries],
        "interpretation": (
            "The seed-level interval describes variation across these seeds on this fixed prompt "
            "set and model. The prompt-and-seed interval is a resampling sensitivity check that "
            "treats prompt IDs as exchangeable. Neither interval establishes performance on other "
            "models, skill hosts, or user workloads. Intervals from few seeds are unstable."
        ),
    }


def _render_repeated_markdown(summary: dict[str, Any]) -> str:
    interval = summary["pass_rate_delta_ci_95"]
    lines = [
        "# Repeated local SQL skill ablation",
        "",
        f"- Model: `{summary['model']}`",
        f"- Skill: `{summary['skill']}`",
        f"- Skill SHA-256: `{summary['skill_sha256']}`",
        f"- Golden SHA-256: `{summary['golden_sha256']}`",
        f"- Fixed prompts: {summary['cases']}",
        f"- Replicates: {summary['replicates']}",
        f"- Mean baseline pass rate: {summary['baseline_pass_rate_mean']:.1%}",
        f"- Mean pass rate with skill: {summary['with_skill_pass_rate_mean']:.1%}",
        f"- Mean paired change: {summary['pass_rate_delta_mean']:+.1%}",
    ]
    if interval is None:
        lines.append(
            f"- Seed-level 95% interval: unavailable; at least {MIN_SEEDS_FOR_INTERVAL} seeds are required"
        )
    else:
        lines.append(
            f"- Seed-level 95% interval: [{interval['lower_95']:+.1%}, {interval['upper_95']:+.1%}]"
        )
    if summary["prompt_and_seed_bootstrap_ci_95"] is None:
        lines.append(
            "- Prompt-and-seed 95% interval: unavailable; at least "
            f"{MIN_PROMPTS_FOR_INTERVAL} prompts and {MIN_SEEDS_FOR_INTERVAL} seeds are required"
        )
    else:
        prompt_interval = summary["prompt_and_seed_bootstrap_ci_95"]
        lines.append(
            "- Prompt-and-seed 95% interval: "
            f"[{prompt_interval['lower_95']:+.1%}, {prompt_interval['upper_95']:+.1%}]"
        )
    if summary.get("excluded_prompts"):
        lines.extend(["", "## Excluded before SQL generation", ""])
        for item in summary["excluded_prompts"]:
            lines.append(f"- `{item['id']}`: {'; '.join(item['reasons'])}")
    lines.extend(
        [
            "",
            "| Seed | Baseline | With skill | Change | Wins | Losses | Ties |",
            "|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in summary["seed_results"]:
        lines.append(
            f"| {row['seed']} | {row['baseline_pass_rate']:.1%} | "
            f"{row['with_skill_pass_rate']:.1%} | {row['pass_rate_delta']:+.1%} | "
            f"{row['wins']} | {row['losses']} | {row['ties']} |"
        )
    lines.extend(["", "## Interpretation", "", summary["interpretation"], ""])
    return "\n".join(lines)


def run_skill_ablation(
    model: str,
    ids: set[str] | None = None,
    base_url: str = local_ollama.DEFAULT_BASE_URL,
    timeout: float = 120.0,
    golden: Path | None = None,
    skill_path: str | Path = DEFAULT_SKILL,
    out_dir: Path | None = None,
    client=None,
    on_progress: Callable[[int, int, str, str], None] | None = None,
    *,
    repetitions: int = 1,
    temperature: float = 0.0,
    seed: int = 42,
) -> tuple[dict[str, Any], Path]:
    """Run one paired comparison or repeat it across distinct local-model seeds."""
    if type(repetitions) is not int or not 1 <= repetitions <= 50:
        raise local_ollama.LocalModelError("Repetitions must be an integer from 1 to 50.")
    if (
        isinstance(temperature, bool)
        or not isinstance(temperature, int | float)
        or not math.isfinite(temperature)
        or not 0 <= temperature <= 2
    ):
        raise local_ollama.LocalModelError("Temperature must be a finite number from 0 to 2.")
    if type(seed) is not int or seed < 0 or seed + repetitions - 1 > 2**31 - 1:
        raise local_ollama.LocalModelError("Seed range must fit non-negative 32-bit integers.")
    if repetitions > 1 and temperature == 0:
        raise local_ollama.LocalModelError(
            "Repeated runs need a temperature above 0 to measure seed variation."
        )
    if repetitions == 1:
        return _run_single_skill_ablation(
            model,
            ids,
            base_url,
            timeout,
            golden,
            skill_path,
            out_dir,
            client,
            on_progress,
            temperature,
            seed,
        )

    parent = Path(out_dir) if out_dir else output_dir() / "eval" / "skill-ablation"
    run_summaries = []
    for replicate, run_seed in enumerate(range(seed, seed + repetitions)):

        def replicate_progress(
            done: int,
            total: int,
            case_id: str,
            variant: str,
            *,
            run_index: int = replicate,
            current_seed: int = run_seed,
        ) -> None:
            if on_progress is not None:
                label = f"seed {current_seed} {variant}"
                on_progress(run_index * total + done, repetitions * total, case_id, label)

        current, current_dir = _run_single_skill_ablation(
            model,
            ids,
            base_url,
            timeout,
            golden,
            skill_path,
            parent,
            client,
            replicate_progress if on_progress is not None else None,
            temperature,
            run_seed,
        )
        current["run_id"] = current_dir.name
        run_summaries.append(current)

    summary = aggregate_replicates(run_summaries)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    run_dir = parent / f"repeated-{stamp}"
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "comparison.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (run_dir / "comparison.md").write_text(_render_repeated_markdown(summary), encoding="utf-8")
    return summary, run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="exact installed Ollama model name")
    parser.add_argument("--ids", help="comma-separated SQL golden prompt ids")
    parser.add_argument("--base-url", default=local_ollama.DEFAULT_BASE_URL)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--golden", type=Path, help="golden YAML path")
    parser.add_argument("--skill", type=Path, default=DEFAULT_SKILL, help="skill file to ablate")
    parser.add_argument("--out", type=Path, help="parent output directory")
    parser.add_argument("--repetitions", type=int, default=1, help="paired seed runs (1–50)")
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.0,
        help="Ollama sampling temperature from 0 to 2; repeated runs need a value above 0",
    )
    parser.add_argument("--seed", type=int, default=42, help="first non-negative Ollama seed")
    args = parser.parse_args(argv)
    ids = {item.strip() for item in args.ids.split(",") if item.strip()} if args.ids else None

    def report_progress(completed: int, total: int, case_id: str, variant: str) -> None:
        print(
            f"[{completed}/{total}] {case_id}: {variant}",
            file=sys.stderr,
            flush=True,
        )

    try:
        summary, run_dir = run_skill_ablation(
            args.model,
            ids,
            args.base_url,
            args.timeout,
            args.golden,
            args.skill,
            args.out,
            on_progress=report_progress,
            repetitions=args.repetitions,
            temperature=args.temperature,
            seed=args.seed,
        )
    except (local_ollama.LocalModelError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if summary.get("replicates", 1) > 1:
        interval = summary["pass_rate_delta_ci_95"]
        interval_text = (
            "unavailable"
            if interval is None
            else f"[{interval['lower_95']:+.1%}, {interval['upper_95']:+.1%}]"
        )
        print(
            f"Mean baseline {summary['baseline_pass_rate_mean']:.1%}; "
            f"with skill {summary['with_skill_pass_rate_mean']:.1%}; "
            f"mean change {summary['pass_rate_delta_mean']:+.1%}; "
            f"seed-level 95% interval {interval_text}; "
            f"prompt-and-seed interval "
            + (
                "unavailable"
                if summary["prompt_and_seed_bootstrap_ci_95"] is None
                else f"[{summary['prompt_and_seed_bootstrap_ci_95']['lower_95']:+.1%}, "
                f"{summary['prompt_and_seed_bootstrap_ci_95']['upper_95']:+.1%}]"
            )
        )
    else:
        print(
            f"Baseline {summary['baseline_passed']}/{summary['cases']}; "
            f"with skill {summary['with_skill_passed']}/{summary['cases']}"
        )
    print(f"Comparison: {run_dir / 'comparison.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
