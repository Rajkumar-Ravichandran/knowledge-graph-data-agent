"""Measure the effect of adding a repository skill to the local SQL-agent prompt."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval import run_eval
from spa.evals import local_ollama
from spa.kg.loader import load_graph
from spa.paths import output_dir

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS_ROOT = REPO_ROOT / "skills"
DEFAULT_SKILL = SKILLS_ROOT / "sql" / "SKILL.md"
MAX_SKILL_BYTES = 50_000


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
) -> tuple[dict[str, Any], Path]:
    """Compare the existing local SQL prompt with the SQL skill included as data."""
    client = client or local_ollama.OllamaClient(base_url, timeout)
    client.require_installed_model(model)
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

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    parent = Path(out_dir) if out_dir else output_dir() / "eval" / "skill-ablation"
    run_dir = parent / stamp
    run_dir.mkdir(parents=True, exist_ok=False)
    variant_dirs = {name: run_dir / name for name in ("baseline", "with-skill")}
    for path in variant_dirs.values():
        path.mkdir()

    graph = load_graph()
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
    summary["model_settings"] = {"temperature": 0, "thinking": False, "seed": "not set"}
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
    (run_dir / "comparison.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (run_dir / "comparison.md").write_text(_render_markdown(summary), encoding="utf-8")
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
        )
    except (local_ollama.LocalModelError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"Baseline {summary['baseline_passed']}/{summary['cases']}; "
        f"with skill {summary['with_skill_passed']}/{summary['cases']}"
    )
    print(f"Comparison: {run_dir / 'comparison.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
