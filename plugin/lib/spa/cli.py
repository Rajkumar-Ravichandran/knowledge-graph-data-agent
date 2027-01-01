"""`spa`: one command line for people, hooks, CI and the agent itself."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

from spa.errors import SpaError
from spa.paths import REPO_ROOT

DEFAULT_MAX_OUTPUT_BYTES = 256 * 1024


def _repo_tool(relpath: str):
    """Import a repo-level tool (eval/, scripts/) that is not part of the installed package."""
    import importlib.util

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    path = REPO_ROOT / relpath
    if not path.exists():
        raise SpaError(f"{relpath} not found: run this from a source checkout of the template.")
    name = relpath.removesuffix(".py").replace("/", ".")
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses and pickling look the module up by name
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def _print_df(df, fmt: str, max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES) -> None:
    if (
        isinstance(max_output_bytes, bool)
        or not isinstance(max_output_bytes, int)
        or max_output_bytes < 1
    ):
        raise SpaError("--max-output-bytes must be a positive integer")
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", newline="") as output:
        if fmt == "json":
            df.to_json(output, orient="records", date_format="iso", indent=2)
        elif fmt == "csv":
            df.to_csv(output, index=False)
        else:
            output.write(df.to_string(index=False) if len(df) else "(no rows)")
        output.flush()
        output_bytes = output.buffer.tell()
        if output_bytes > max_output_bytes:
            raise SpaError(
                f"Formatted output is {output_bytes:,} bytes, above the "
                f"{max_output_bytes:,}-byte limit. Add a LIMIT or aggregate the query, "
                "or set a larger --max-output-bytes value."
            )
        output.seek(0)
        shutil.copyfileobj(output, sys.stdout)
        if fmt == "table" or fmt == "json":
            print()


def _write_df_new(df, fmt: str, output_path: str | Path) -> tuple[Path, int]:
    """Write a complete query result to a new local file without replacing a target."""
    target = Path(output_path)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w+",
            encoding="utf-8",
            newline="",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            if fmt == "json":
                df.to_json(output, orient="records", date_format="iso", indent=2)
            elif fmt == "csv":
                df.to_csv(output, index=False)
            else:
                output.write(df.to_string(index=False) if len(df) else "(no rows)")
            output.flush()
            os.fsync(output.fileno())
        size = temporary_path.stat().st_size
        os.link(temporary_path, target)
        return target, size
    except FileExistsError as exc:
        raise SpaError(f"output already exists; refusing to replace it: {target}") from exc
    except OSError as exc:
        raise SpaError(f"cannot write query result to {target}: {exc}") from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _spreadsheet_safe_df(df):
    """Prefix formula-like text cells so spreadsheet apps treat them as text."""
    dangerous_prefixes = ("=", "+", "-", "@", "\t", "\r", "\n")

    def escape(value):
        if not isinstance(value, str):
            return value
        trimmed = value.lstrip()
        if value.startswith(dangerous_prefixes) or trimmed.startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    return df.map(escape)


def cmd_data(a: argparse.Namespace) -> int:
    from spa.data.generate import Config, write_warehouse
    from spa.paths import demo_db

    path = Path(a.path) if a.path else demo_db()
    counts = write_warehouse(path, Config(seed=a.seed))
    print(f"Wrote {path}")
    for name, n in counts.items():
        print(f"  {name:10} {n:>8,} rows")
    print(f"Ground truth (not readable by the agent): {path.with_name('ground_truth.json')}")
    return 0


def cmd_voc_transcribe(a: argparse.Namespace) -> int:
    from datetime import date

    from spa.voc.audio import transcribe_local_audio

    try:
        transcript = transcribe_local_audio(
            a.audio,
            a.out,
            topic=a.topic,
            contact_date=date.fromisoformat(a.date),
            model=a.model,
        )
    except (FileNotFoundError, FileExistsError, RuntimeError, ValueError) as exc:
        raise SpaError(str(exc)) from exc
    print(f"Imported one draft transcript into {a.out}")
    print("Review transcription accuracy before analysis.")
    print(f"Transcript characters: {len(transcript)}")
    return 0


def cmd_kg(a: argparse.Namespace) -> int:
    from spa.kg import load_graph

    if a.kg_cmd == "export-ossie":
        from spa.kg.ossie import export_ossie
        from spa.kg.validate import validate

        validation = validate()
        if not validation.ok(strict=True):
            raise SpaError(
                "cannot export an invalid knowledge graph; run `spa kg validate --strict`"
            )
        print(json.dumps(export_ossie(load_graph(), a.out), indent=2, sort_keys=True))
        return 0
    if a.kg_cmd == "import-ossie":
        from spa.kg.ossie import import_ossie_drafts

        result = import_ossie_drafts(a.file)
        print(json.dumps(result, indent=2, sort_keys=True))
        print("Imported definitions are staged for review. Approve each draft only after review.")
        return 0
    if a.kg_cmd == "import-ossie-relationships":
        from spa.kg.ossie import import_ossie_relationship_drafts

        result = import_ossie_relationship_drafts(a.file)
        print(json.dumps(result, indent=2, sort_keys=True))
        print("Imported joins are staged for review. Approve each draft only after review.")
        return 0
    if a.kg_cmd == "pack":
        from spa.kg.bundle import pack_knowledge_graph
        from spa.paths import KG_ROOT

        print(json.dumps(pack_knowledge_graph(KG_ROOT, a.out), indent=2, sort_keys=True))
        return 0
    if a.kg_cmd == "verify":
        from spa.kg.bundle import verify_knowledge_bundle

        print(json.dumps(verify_knowledge_bundle(a.bundle), indent=2, sort_keys=True))
        return 0
    if a.kg_cmd == "compare":
        from spa.kg.bundle import compare_knowledge_bundles

        print(
            json.dumps(compare_knowledge_bundles(a.previous, a.current), indent=2, sort_keys=True)
        )
        return 0
    if a.kg_cmd == "validate":
        from spa.kg.index import index_is_current
        from spa.kg.validate import validate

        files = [Path(f) for f in a.files] if a.files else None
        missing = [str(f) for f in files or [] if not f.exists()]
        if missing:
            raise SpaError(f"no such file(s): {', '.join(missing)}")
        report = validate(files=files)
        if files and report.checked == 0:
            raise SpaError("none of the given files is a knowledge graph node")
        for issue in report.issues:
            print(issue)
        ok = report.ok(a.strict, fail_stale=a.fail_stale)
        if not a.files and not index_is_current():
            print("ERROR   knowledge_graph/INDEX.md is out of date: run `spa kg index`")
            ok = False
        print(
            f"{report.n_nodes} nodes, {len(report.errors(a.strict))} blocking issues"
            f"{' (strict)' if a.strict else ''}: {'OK' if ok else 'FAIL'}"
        )
        return 0 if ok else 1
    if a.kg_cmd == "provenance":
        from spa.kg.provenance import audit_provenance

        graph = load_graph()
        if graph.errors:
            details = "; ".join(f"{path}: {message}" for path, message in graph.errors[:5])
            raise SpaError(f"cannot audit an invalid knowledge graph: {details}")
        report = audit_provenance(graph)
        coverage = report.cited_nodes / report.total_nodes if report.total_nodes else 1.0
        print(
            f"Source coverage: {report.cited_nodes}/{report.total_nodes} nodes "
            f"({coverage:.1%}); {len(report.registered_sources)} registered source(s)"
        )
        print("By node type:")
        for node_type, total in sorted(report.total_by_type.items()):
            cited = report.cited_by_type.get(node_type, 0)
            print(f"  {node_type:20} {cited}/{total}")
        if a.details and report.missing_citations:
            print("Nodes without a citation to a registered source:")
            for path in report.missing_citations:
                print(f"  {path}")
        if report.unknown_citations:
            print("Citations missing from SOURCES.md:")
            for path, source_id in report.unknown_citations:
                print(f"  {path}: {source_id}")
        failed = bool(report.unknown_citations) or (
            a.fail_missing and bool(report.missing_citations)
        )
        return 1 if failed else 0
    if a.kg_cmd == "source-impact":
        from spa.kg.provenance import source_impact

        graph = load_graph()
        if graph.errors:
            details = "; ".join(f"{path}: {message}" for path, message in graph.errors[:5])
            raise SpaError(
                f"cannot inspect source impact for an invalid knowledge graph: {details}"
            )
        nodes = source_impact(graph, a.source_id)
        result = {
            "source_id": a.source_id,
            "node_count": len(nodes),
            "nodes": [
                {
                    "id": node.id,
                    "type": node.type,
                    "last_verified": node.last_verified,
                    "path": node.path,
                }
                for node in nodes
            ],
        }
        if a.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(f"Source {a.source_id}: {len(nodes)} dependent live node(s)")
            for node in nodes:
                verified = node.last_verified or "not recorded"
                print(f"  {node.id} ({node.type}; verified {verified}) — {node.path}")
            if not nodes:
                print("  No live nodes cite this source.")
        return 0
    if a.kg_cmd == "history":
        from spa.kg.history import node_history

        graph = load_graph()
        node = graph.require(a.node_id)
        as_of = None
        if a.as_of:
            try:
                as_of = date.fromisoformat(a.as_of)
            except ValueError as exc:
                raise SpaError("--as-of must use YYYY-MM-DD format") from exc
        report = node_history(node.path, as_of=as_of, limit=a.limit)
        if a.json:
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        if as_of:
            snapshot = report["snapshot"]
            if snapshot is None:
                print(f"No committed version of {a.node_id} exists on or before {as_of}.")
            else:
                print(f"{a.node_id} as of {as_of}: {snapshot['commit'][:12]}")
                print(f"  Committed: {snapshot['committed_at']}")
                print(f"  Change: {snapshot['subject']}")
                print(f"  Last verified: {snapshot.get('last_verified') or 'not recorded'}")
                sources = snapshot.get("source_ids") or []
                print(f"  Source IDs: {', '.join(sources) if sources else 'none recorded'}")
        else:
            print(f"Committed versions for {a.node_id} ({report['node_path']}):")
            for item in report["history"]:
                sources = item.get("source_ids") or []
                print(f"  {item['committed_at']}  {item['commit'][:12]}  {item['subject']}")
                print(
                    f"    last_verified={item.get('last_verified') or 'not recorded'}; "
                    f"sources={','.join(sources) if sources else 'none'}"
                )
            if not report["history"]:
                print("  No committed versions found.")
            if report["history_truncated"]:
                print(f"  Showing the newest {a.limit} versions; use --limit to show more.")
        print(f"Note: {report['limitation']}")
        return 0
    if a.kg_cmd == "change-impact":
        from spa.kg.change_impact import analyze_change_impact

        graph = load_graph()
        if graph.errors:
            details = "; ".join(f"{path}: {message}" for path, message in graph.errors[:5])
            raise SpaError(f"cannot inspect code impact for an invalid knowledge graph: {details}")
        report = analyze_change_impact(graph, Path.cwd(), a.base)
        if a.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(f"Potential metric impact relative to {report['base']}")
            print(f"Analyzed SQL/Python files: {report['files_analyzed']}")
            for item in report["files"]:
                print(f"  {item['path']}")
                if item["source_tables"]:
                    print(f"    reads: {', '.join(item['source_tables'])}")
                if item["target_tables"]:
                    print(f"    writes: {', '.join(item['target_tables'])}")
                if item["added_source_tables"]:
                    print(f"    added reads: {', '.join(item['added_source_tables'])}")
                if item["removed_source_tables"]:
                    print(f"    removed reads: {', '.join(item['removed_source_tables'])}")
                if item["added_target_tables"]:
                    print(f"    added writes: {', '.join(item['added_target_tables'])}")
                if item["removed_target_tables"]:
                    print(f"    removed writes: {', '.join(item['removed_target_tables'])}")
                if item["potential_metrics"]:
                    print(f"    potential metrics: {', '.join(item['potential_metrics'])}")
                if item["parse_fallbacks"]:
                    print(f"    warning: {item['lineage_note']}")
            if report["potential_metrics"]:
                print("Potentially affected metrics:")
                for metric in report["potential_metrics"]:
                    print(f"  {metric['id']} — {metric['title']} ({metric['path']})")
            else:
                print("No documented metric dependency was found.")
            if report["unmapped_tables"]:
                print(f"Unmapped tables: {', '.join(report['unmapped_tables'])}")
            if report["skipped_files"]:
                print(f"Skipped files: {len(report['skipped_files'])}")
            print("This is a static candidate report. It does not prove that a metric changed.")
        return 0
    if a.kg_cmd == "index":
        from spa.kg.index import write_index

        print(f"Wrote {write_index()}")
        return 0
    if a.kg_cmd == "resolve":
        from spa.kg.resolve import resolve

        r = resolve(a.question, load_graph())
        if a.json:
            print(json.dumps(r.to_dict(), indent=2))
        else:
            print(r.to_markdown(), end="")
        out = a.out or a.write
        if out:
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text(r.to_markdown(), encoding="utf-8")
            print(f"Wrote {out}", file=sys.stderr)
        return 0
    if a.kg_cmd == "show":
        node = load_graph().require(a.node_id)
        if node.raw_markdown is None:
            raise SpaError(f"Source text is unavailable for node: {node.id}")
        print(node.raw_markdown, end="")
        return 0
    if a.kg_cmd == "review":
        from spa.kg import review

        action, node_id = a.action or "list", a.node_id
        if a.impact_id:
            action, node_id = "impact", a.impact_id
        for flag in ("diff", "approve", "reject"):
            if getattr(a, f"{flag}_id"):
                action, node_id = flag, getattr(a, f"{flag}_id")
        if action in {"diff", "impact", "approve", "reject"} and not node_id:
            raise SpaError(f"`spa kg review {action}` needs a node id")
        if action == "list":
            drafts = review.list_drafts()
            root = load_graph().root
            for d in drafts:
                problems = review.check_draft(d, root)
                state = "valid" if not problems else f"{len(problems)} problem(s)"
                print(f"{d.id:32} {d.change_type:10} {d.target:48} {state}")
                for p in problems:
                    print(f"    {p.message}")
            print(f"{len(drafts)} staged draft(s)")
        elif action == "reindex":
            print(f"Wrote {review.write_pending_index()}")
        elif action == "diff":
            print(review.diff(node_id) or "(no differences)")
        elif action == "impact":
            report = review.impact(node_id)
            print(json.dumps(report, indent=2, sort_keys=True))
        elif action == "approve":
            from spa.kg.index import write_index

            print(f"Approved -> {review.approve(node_id)}. Regenerated INDEX.md; commit both.")
            write_index()
            review.write_pending_index()
        elif action == "reject":
            print(f"Rejected -> {review.reject(node_id, a.note or 'no reason given')}")
            review.write_pending_index()
        return 0
    if a.kg_cmd == "drift":
        from spa.sql.schema_cache import schema_drift

        drift = schema_drift(load_graph())
        for table, issues in drift.items():
            for issue in issues:
                print(f"{table}: {issue}")
        print(f"{sum(map(len, drift.values()))} drift issue(s) across {len(drift)} table(s)")
        return 1 if any(drift.values()) else 0
    if a.kg_cmd == "draft-table":
        from spa.scaffold import draft_table_node

        print(
            f"Staged {draft_table_node(a.table, domain=a.domain)}; fill in the TODOs, then "
            f"`spa kg review approve {a.table.split('.')[-1].lower()}`."
        )
        return 0
    if a.kg_cmd == "draft-unity-catalog-table":
        from spa.scaffold import draft_unity_catalog_table

        staged = draft_unity_catalog_table(
            a.table,
            base_url=a.base_url,
            allow_remote=a.allow_remote,
            domain=a.domain,
        )
        print(
            f"Staged {staged}; review the metadata and complete grain, filters and caveats, "
            f"then `spa kg review approve {a.table.rsplit('.', 1)[-1].lower()}`."
        )
        return 0
    return 2


def cmd_evidence(a: argparse.Namespace) -> int:
    from spa.evidence import verify_langextract_jsonl, verify_mineru_middle_json

    if a.evidence_cmd == "verify-mineru":
        report = verify_mineru_middle_json(a.path, require_full_document=a.require_full_document)
        payload = report.to_dict()
        if a.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            state = "OK" if report.ok else "FAIL"
            provenance = [
                f"source: {report.file_suffix or 'not reported'}",
                f"producer: {report.producer_version or 'not reported'}",
                f"tier: {report.tier or 'not reported'}",
                f"parse mode: {report.parse_mode or 'not reported'}",
            ]
            print(
                f"MinerU Middle JSON {report.schema_version}: {report.pages} page(s), "
                f"{report.blocks} block(s); {'; '.join(provenance)}; "
                f"full document: {report.full_document}; "
                f"{len(report.findings)} finding(s): {state}"
            )
            for finding in report.findings:
                location = []
                if finding.page_idx is not None:
                    location.append(f"page {finding.page_idx}")
                if finding.block_index is not None:
                    location.append(f"block {finding.block_index}")
                print(f"  {finding.code}" + (f" ({', '.join(location)})" if location else ""))
            if a.require_full_document and report.full_document is not True:
                print("  full document required; MinerU did not confirm a full-document parse")
        return 0 if report.ok else 1

    report = verify_langextract_jsonl(a.path)
    payload = report.to_dict()
    failed = not report.ok or (a.require_all_grounded and report.ungrounded > 0)
    if a.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        state = "FAIL" if failed else "OK"
        print(
            f"LangExtract spans: {report.grounded}/{report.extractions} grounded; "
            f"{report.ungrounded} ungrounded; {len(report.findings)} finding(s): {state}"
        )
        for finding in report.findings:
            location = f"line {finding.line}, extraction {finding.extraction}"
            if finding.document_id:
                location += f" ({finding.document_id})"
            print(f"  {finding.code}: {location}")
        if a.require_all_grounded and report.ungrounded:
            print("  ungrounded extractions are not allowed")
    return 1 if failed else 0


def cmd_sql(a: argparse.Namespace) -> int:
    from spa.sql.executor import run_sql

    if a.spreadsheet_safe and a.format != "csv":
        raise SpaError("--spreadsheet-safe requires --format csv")
    sources = [x for x in (a.query, a.sql_opt, a.file) if x] + (["-"] if a.stdin else [])
    if len(sources) != 1:
        raise SpaError("Give exactly one of: a query argument, --sql, --file/-f, or --stdin.")
    if a.file:
        sql = Path(a.file).read_text(encoding="utf-8")
    elif a.stdin or sources[0] == "-":
        sql = sys.stdin.read()
    else:
        sql = sources[0]
    res = run_sql(
        sql,
        use_cache=not a.no_cache,
        case_sensitive_quoted_identifiers=a.case_sensitive_quoted_identifiers,
    )
    output_df = _spreadsheet_safe_df(res.df) if a.spreadsheet_safe else res.df
    for w in res.warnings:
        print(f"WARNING: {w}", file=sys.stderr)
    if a.out:
        target, size = _write_df_new(output_df, a.format, a.out)
        count = len(output_df)
        unit = "row" if count == 1 else "rows"
        print(f"Wrote {count:,} {unit} ({size:,} bytes) to {target}")
    else:
        _print_df(output_df, a.format, a.max_output_bytes)
    return 0


def cmd_metric(a: argparse.Namespace) -> int:
    from spa.kg import load_graph
    from spa.sql.builder import build_metric_sql
    from spa.sql.executor import run_sql

    graph = load_graph()
    filters = _filters(a.filter)
    notes: list[str] = []
    sql = build_metric_sql(
        graph,
        a.metric,
        a.start,
        a.end,
        segment=a.segment,
        by=[d for d in (a.by or "").split(",") if d],
        grain=a.grain,
        filters=filters,
        partial_periods=a.partial_periods,
        notes=notes,
    )
    for n in notes:
        print(f"WARNING: {n}", file=sys.stderr)
    if a.show_sql:
        print(sql, file=sys.stderr)
    res = run_sql(sql, graph)
    for w in res.warnings:
        print(f"WARNING: {w}", file=sys.stderr)
    _print_df(res.df, a.format, a.max_output_bytes)
    return 0


def _filters(items: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for kv in items or []:
        key, sep, value = kv.partition("=")
        key = key.strip()
        value = value.strip()
        if not sep or not key or not value:
            raise SpaError(f"--filter expects dimension=value, got {kv!r}")
        if key in out:
            raise SpaError(
                f"--filter dimension {key!r} was specified more than once; use one value per dimension"
            )
        out[key] = value
    return out


def _window(text: str) -> tuple[str, str]:
    start, _, end = text.partition(":")
    if not end:
        raise argparse.ArgumentTypeError("use START:END, e.g. 2025-08-04:2025-08-17")
    return start, end


def cmd_rca(a: argparse.Namespace) -> int:
    from spa.kg import load_graph
    from spa.rca import run_rca

    filters = _filters(a.filter)
    r = run_rca(
        load_graph(),
        a.metric,
        a.baseline,
        a.current,
        dims=[d for d in (a.dims or "").split(",") if d] or None,
        segment=a.segment,
        filters=filters,
    )
    md = r.to_markdown()
    print(md, end="")
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        out.with_suffix(".evidence.json").write_text(
            json.dumps(
                {
                    "numbers": r.evidence_numbers(),
                    "facts": r.facts(),
                    "canonical": r.canonical(),
                    "queries": r.queries,
                },
                indent=2,
            )
        )
        print(f"\nWrote {out} and {out.with_suffix('.evidence.json')}", file=sys.stderr)
    return 0


def cmd_judge(a: argparse.Namespace) -> int:
    from spa.judge import judge_report
    from spa.judge_l2 import parse_l2_review
    from spa.kg import load_graph

    text = Path(a.report).read_text(encoding="utf-8")
    evidence, facts, locked_sections = None, None, None
    ev_path = Path(a.evidence) if a.evidence else Path(a.report).with_suffix(".evidence.json")
    if ev_path.exists():
        try:
            payload = json.loads(ev_path.read_text())
        except json.JSONDecodeError as e:
            raise SpaError(f"Evidence file is not valid JSON: {e}") from e
        if not isinstance(payload, dict):
            raise SpaError("Evidence file must be a JSON object with a `numbers` list.")
        evidence, facts = payload.get("numbers"), payload.get("facts")
        locked_sections = payload.get("locked_sections")
        if isinstance(facts, dict) and isinstance(payload.get("canonical"), dict):
            facts = {**facts, "canonical": payload["canonical"]}
        if not isinstance(evidence, list) or not all(
            isinstance(x, int | float) and not isinstance(x, bool) for x in evidence
        ):
            raise SpaError("Evidence `numbers` must be a list of numbers.")
        if facts is not None and not isinstance(facts, dict):
            raise SpaError("Evidence `facts` must be an object.")
        if locked_sections is not None:
            required = {"Answer", "Evidence", "Method", "Caveats", "SIGNALS"}
            if not isinstance(locked_sections, dict) or set(locked_sections) != required:
                raise SpaError(
                    "Evidence `locked_sections` must contain Answer, Evidence, Method, "
                    "Caveats and SIGNALS."
                )
            if not all(isinstance(value, str) for value in locked_sections.values()):
                raise SpaError("Evidence `locked_sections` values must be strings.")
    elif a.evidence:
        raise SpaError(f"Evidence file not found: {ev_path}")
    if a.require_evidence and evidence is None:
        raise SpaError("--require-evidence: no evidence file, so numbers cannot be checked.")
    verdict = judge_report(text, load_graph(), evidence, facts, locked_sections)
    l2 = None
    if a.l2_review and verdict.passed:
        try:
            l2_text = Path(a.l2_review).read_text(encoding="utf-8")
            l2 = parse_l2_review(l2_text)
        except ValueError as e:
            raise SpaError(f"L2 review is invalid: {e}") from e
    if a.json:
        l1_payload = {
            "verdict": "PASS" if verdict.passed else "FAIL",
            "grounding_checked": verdict.grounding_checked,
            "checks": [{"name": n, "passed": ok, "detail": d} for n, ok, d in verdict.checks],
        }
        payload = l1_payload
        if a.l2_review:
            payload = {
                "verdict": "PASS" if verdict.passed and l2 and l2.passed else "FAIL",
                "l1": l1_payload,
                "l2": l2.to_dict() if l2 else {"verdict": "SKIPPED", "reason": "L1 failed"},
            }
        print(json.dumps(payload, indent=2))
    else:
        print(verdict.render())
        if a.l2_review:
            print()
            print(l2.render() if l2 else "L2 verdict: SKIPPED (L1 must pass first)")
    return 0 if verdict.passed and (not a.l2_review or (l2 is not None and l2.passed)) else 1


def cmd_quality_drift(a: argparse.Namespace) -> int:
    import pandas as pd

    from spa.analytics import MissingDependency
    from spa.analytics.drift import compare_cohorts

    try:
        reference = _read_drift_cohort(a.reference, pd)
        current = _read_drift_cohort(a.current, pd)
    except (OSError, ValueError) as exc:
        raise SpaError(f"could not read cohort CSV: {exc}") from exc
    columns = [column.strip() for column in a.columns.split(",")]
    try:
        report = compare_cohorts(
            reference,
            current,
            columns,
            alpha=a.alpha,
            min_samples=a.min_samples,
            min_effect=a.min_effect,
        )
    except MissingDependency as exc:
        raise SpaError(str(exc)) from exc
    print(json.dumps(report.to_dict(), indent=2) if a.json else report.to_markdown())
    return 1 if report.status == "fail" else 0


def cmd_quality_profile(a: argparse.Namespace) -> int:
    import pandas as pd

    from spa.analytics.data_quality import numeric_profile

    try:
        frame = _read_drift_cohort(a.csv, pd)
        result = numeric_profile(
            frame,
            a.column,
            minimum=a.minimum,
            maximum=a.maximum,
            outlier_z=None if a.no_outliers else a.outlier_z,
        )
    except (OSError, ValueError) as exc:
        raise SpaError(f"could not profile CSV column: {exc}") from exc
    payload = {
        "check": result.check,
        "status": result.status,
        "detail": result.detail,
        "value": result.value,
        "findings": result.data.to_dict(orient="records") if result.data is not None else [],
    }
    print(
        json.dumps(payload, indent=2, default=str)
        if a.json
        else f"{result.status.upper()}: {result.detail}"
    )
    return 1 if result.status == "fail" else 0


def _read_drift_cohort(path: str, pandas_module):
    """Reject duplicate raw CSV headers before pandas silently renames them."""
    header_frame = pandas_module.read_csv(
        path, header=None, nrows=1, dtype=str, keep_default_na=False
    )
    if not header_frame.empty:
        header = header_frame.iloc[0].tolist()
        seen: set[str] = set()
        duplicates: list[str] = []
        for name in header:
            if name in seen and name not in duplicates:
                duplicates.append(name)
            seen.add(name)
        if duplicates:
            raise ValueError(f"CSV has duplicate column names: {', '.join(duplicates)}")
    return pandas_module.read_csv(path)


def cmd_eval(a: argparse.Namespace) -> int:
    """Golden SQL/trap/RCA prompts: delegates to eval/run_eval.py (canonical)."""
    return int(_repo_tool("eval/run_eval.py").main(a.rest) or 0)


def cmd_eval_agent(a: argparse.Namespace) -> int:
    """Run a live agent function: resolver accuracy, SQL result match, RCA ground truth."""
    from spa.evals.runner import run_all

    suites = tuple(x for x in a.suites.split(",") if x)
    report = run_all(suites, a.agent)
    for s_ in report["summary"]:
        print(f"{s_['suite']:9} {s_['passed']:>3}/{s_['n']:<3} {s_['score'] * 100:5.1f}%")
    for name, items in report["items"].items():
        for i in items:
            if not i["pass"]:
                print(f"  FAIL {name}/{i['id']}: {i.get('wrong') or i.get('error')}")
    print(f"Scorecard: {report['path']}")
    floor = 1.0 if a.fail_under is None else a.fail_under
    return 0 if all(s_["score"] >= floor for s_ in report["summary"]) else 1


def cmd_scan(a: argparse.Namespace) -> int:
    """Secrets and private-name scan: delegates to scripts/scan_sensitive.py (canonical)."""
    return int(_repo_tool("scripts/scan_sensitive.py").main(a.rest) or 0)


def cmd_cache(a: argparse.Namespace) -> int:
    import shutil

    from spa.paths import cache_dir

    root = cache_dir()
    n = sum(1 for p in root.rglob("*") if p.is_file()) if root.exists() else 0
    if root.exists():
        shutil.rmtree(root)
    print(f"Removed {n} cached file(s) from {root}")
    return 0


def cmd_new_domain(a: argparse.Namespace) -> int:
    from spa.scaffold import new_domain

    print(f"Created {new_domain(a.name)}")
    return 0


def cmd_doctor(a: argparse.Namespace) -> int:
    try:
        from spa import doctor  # richer checks, when the tools layer provides them
    except ImportError:
        doctor = None
    if doctor is not None and hasattr(doctor, "main"):
        return int(doctor.main(a.rest) or 0)
    import os

    from spa.kg.validate import validate
    from spa.paths import demo_db, spa_home
    from spa.sql.backends import get_backend

    checks = []
    report = validate()
    checks.append(("knowledge graph valid", report.ok(), f"{report.n_nodes} nodes"))
    backend = get_backend()
    checks.append(("backend", True, backend.name))
    if backend.name == "duckdb":
        checks.append(("demo warehouse exists", demo_db().exists(), str(demo_db())))
    checks.append(("data home outside repo", True, str(spa_home())))
    deny = Path(os.environ.get("SPA_DENYLIST", Path.home() / ".spa" / "denylist.txt"))
    checks.append(("private denylist", deny.exists(), f"{deny} (optional; used by `spa scan`)"))
    for name, ok, detail in checks:
        print(f"[{'ok' if ok else '--'}] {name}: {detail}")
    return 0 if all(ok for name, ok, _ in checks if name != "private denylist") else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="spa", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    voc = sub.add_parser("voc", help="voice-of-customer tools")
    voc_sub = voc.add_subparsers(dest="voc_cmd", required=True)
    transcribe = voc_sub.add_parser(
        "transcribe",
        help="transcribe local audio with TinyASR into a new, isolated VOC database",
    )
    transcribe.add_argument("audio", help="local audio file supported by TinyASR")
    transcribe.add_argument("--out", required=True, help="new local DuckDB path")
    transcribe.add_argument("--topic", required=True, help="VOC topic label for this recording")
    transcribe.add_argument("--date", required=True, help="contact date in YYYY-MM-DD format")
    transcribe.add_argument(
        "--model", required=True, help="TinyASR model ID already cached locally"
    )
    transcribe.set_defaults(fn=cmd_voc_transcribe)

    d = sub.add_parser("data", help="demo warehouse")
    dsub = d.add_subparsers(dest="data_cmd", required=True)
    g = dsub.add_parser("generate", help="write the synthetic Acme Support warehouse")
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--path", help="output .duckdb path (default $SPA_HOME/demo/acme.duckdb)")
    g.set_defaults(fn=cmd_data)

    k = sub.add_parser("kg", help="knowledge graph")
    ksub = k.add_subparsers(dest="kg_cmd", required=True)
    ossie = ksub.add_parser(
        "export-ossie", help="export supported tables and metrics as Apache Ossie YAML"
    )
    ossie.add_argument(
        "--out", required=True, help="new .ossie.yaml path; existing files are preserved"
    )
    import_ossie = ksub.add_parser(
        "import-ossie", help="stage supported Apache Ossie definitions for human review"
    )
    import_ossie.add_argument("file", help="local Apache Ossie YAML model")
    import_ossie_relationships = ksub.add_parser(
        "import-ossie-relationships",
        help="stage Apache Ossie table relationships after table approval",
    )
    import_ossie_relationships.add_argument("file", help="local Apache Ossie YAML model")
    v = ksub.add_parser("validate", help="validate nodes against SCHEMA.md")
    v.add_argument("--strict", action="store_true", help="warnings fail too (except staleness)")
    v.add_argument(
        "--fail-stale",
        action="store_true",
        help="nodes not verified recently fail too (use in a scheduled freshness job)",
    )
    v.add_argument("--files", nargs="*", help="only these node files")
    pack = ksub.add_parser("pack", help="write a deterministic, integrity-checked KG snapshot")
    pack.add_argument(
        "--out", required=True, help="new .spakg bundle path; existing files are preserved"
    )
    verify = ksub.add_parser("verify", help="verify bundle digests and the KG schema")
    verify.add_argument("bundle", help="local .spakg file")
    compare = ksub.add_parser(
        "compare", help="verify and compare two knowledge graph bundle snapshots"
    )
    compare.add_argument("previous", help="earlier .spakg bundle")
    compare.add_argument("current", help="newer .spakg bundle")
    provenance = ksub.add_parser(
        "provenance", help="audit node citations against the SOURCES.md registry"
    )
    provenance.add_argument(
        "--fail-missing",
        action="store_true",
        help="return 1 when any live node lacks a citation to a registered source",
    )
    provenance.add_argument(
        "--details", action="store_true", help="list paths for nodes without citations"
    )
    source_impact = ksub.add_parser(
        "source-impact", help="list live nodes that depend on one registered source"
    )
    source_impact.add_argument(
        "source_id", help="registered source id from knowledge_graph/SOURCES.md"
    )
    source_impact.add_argument(
        "--json", action="store_true", help="print a machine-readable report"
    )
    history = ksub.add_parser(
        "history", help="inspect committed versions and source IDs for one KG node"
    )
    history.add_argument("node_id", help="current knowledge-graph node ID")
    history.add_argument(
        "--as-of",
        metavar="YYYY-MM-DD",
        help="show the latest committed version on or before this date",
    )
    history.add_argument(
        "--limit", type=_positive_int, default=20, help="maximum versions to list (1-100)"
    )
    history.add_argument("--json", action="store_true", help="print a machine-readable report")
    change_impact = ksub.add_parser(
        "change-impact",
        help="map changed SQL files to documented tables and potential metric impact",
    )
    change_impact.add_argument(
        "--base",
        required=True,
        help="Git base reference; compare its tree with the current working tree",
    )
    change_impact.add_argument(
        "--json", action="store_true", help="print a machine-readable report"
    )
    ksub.add_parser("index", help="regenerate INDEX.md")
    r = ksub.add_parser("resolve", help="map a question to KG nodes (the mandatory gate)")
    r.add_argument("question")
    r.add_argument("--json", action="store_true")
    r.add_argument("--out", help="also write the resolution artifact (markdown) to this path")
    r.add_argument("--write", help=argparse.SUPPRESS)
    s = ksub.add_parser("show", help="print a node")
    s.add_argument("node_id")
    rv = ksub.add_parser("review", help="curate agent-proposed changes (default: list)")
    rv.add_argument(
        "action", nargs="?", choices=["list", "diff", "impact", "approve", "reject", "reindex"]
    )
    rv.add_argument("node_id", nargs="?")
    rv.add_argument(
        "--impact", dest="impact_id", metavar="ID", help="show staged dependency impact"
    )
    rv.add_argument(
        "--diff", dest="diff_id", metavar="ID", help="compare a draft with the live node"
    )
    rv.add_argument(
        "--approve", dest="approve_id", metavar="ID", help="validate and promote a draft"
    )
    rv.add_argument("--reject", dest="reject_id", metavar="ID", help="move a draft to _rejected/")
    rv.add_argument("--note", help="reason, with --reject")
    ksub.add_parser("drift", help="compare KG table columns with the live warehouse schema")
    dt_ = ksub.add_parser("draft-table", help="stage a table node from warehouse metadata")
    dt_.add_argument("table")
    dt_.add_argument("--domain")
    uc = ksub.add_parser(
        "draft-unity-catalog-table",
        help="stage a table node from read-only Unity Catalog metadata",
    )
    uc.add_argument("table", help="fully qualified catalog.schema.table name")
    uc.add_argument(
        "--base-url",
        default="http://127.0.0.1:8080/api/2.1/unity-catalog",
        help="Unity Catalog REST base URL (default: local server on 127.0.0.1:8080)",
    )
    uc.add_argument(
        "--allow-remote",
        action="store_true",
        help="allow an explicitly configured remote HTTPS Unity Catalog endpoint",
    )
    uc.add_argument("--domain")
    k.set_defaults(fn=cmd_kg)

    evidence = sub.add_parser("evidence", help="check source-grounded extraction evidence")
    evidence_sub = evidence.add_subparsers(dest="evidence_cmd", required=True)
    langextract = evidence_sub.add_parser(
        "verify-langextract",
        help="verify LangExtract JSONL character spans against embedded source text",
    )
    langextract.add_argument("path", help="local annotated-document JSONL file")
    langextract.add_argument(
        "--require-all-grounded",
        action="store_true",
        help="fail when any extraction has a null char_interval",
    )
    langextract.add_argument("--json", action="store_true", help="print a JSON report")
    langextract.set_defaults(fn=cmd_evidence)

    mineru = evidence_sub.add_parser(
        "verify-mineru",
        help="check page and block identity in MinerU Middle JSON 2.1",
    )
    mineru.add_argument("path", help="local MinerU Middle JSON file")
    mineru.add_argument(
        "--require-full-document",
        action="store_true",
        help="fail unless MinerU marks the parse as a full document",
    )
    mineru.add_argument("--json", action="store_true", help="print a JSON report")
    mineru.set_defaults(fn=cmd_evidence)

    q = sub.add_parser("sql", help="run one read-only query through the contract")
    q.add_argument("query", nargs="?", help="the query (or - for stdin)")
    q.add_argument("--sql", dest="sql_opt", help="the query, as an option")
    q.add_argument("-f", "--file", help="read the query from a file")
    q.add_argument("--stdin", action="store_true", help="read the query from stdin")
    q.add_argument("--format", choices=["table", "json", "csv"], default="table")
    q.add_argument(
        "--spreadsheet-safe",
        action="store_true",
        help="prefix formula-like CSV text cells with an apostrophe",
    )
    q.add_argument(
        "--out",
        help="write the full result to a new local file; an existing path is never replaced",
    )
    q.add_argument(
        "--max-output-bytes",
        type=_positive_int,
        default=DEFAULT_MAX_OUTPUT_BYTES,
        help="maximum formatted result size written to stdout (default: 262144)",
    )
    q.add_argument("--no-cache", action="store_true")
    q.add_argument(
        "--case-sensitive-quoted-identifiers",
        action="store_true",
        help="match quoted table, column, and alias names with case-sensitive semantics",
    )
    q.set_defaults(fn=cmd_sql)

    m = sub.add_parser("metric", help="compute a metric from its KG definition")
    m.add_argument("metric")
    m.add_argument("--start", required=True)
    m.add_argument("--end", required=True)
    m.add_argument("--segment")
    m.add_argument("--by", help="comma-separated dimension ids")
    m.add_argument("--filter", action="append", help="dimension=value (repeatable)")
    m.add_argument("--grain", choices=["day", "week", "month", "quarter", "year"])
    m.add_argument(
        "--partial-periods",
        action="store_true",
        help="keep partial first/last periods (adds days_in_period) instead of clipping",
    )
    m.add_argument("--format", choices=["table", "json", "csv"], default="table")
    m.add_argument(
        "--max-output-bytes",
        type=_positive_int,
        default=DEFAULT_MAX_OUTPUT_BYTES,
        help="maximum formatted result size written to stdout (default: 262144)",
    )
    m.add_argument("--show-sql", action="store_true")
    m.set_defaults(fn=cmd_metric)

    rc = sub.add_parser("rca", help="root cause analysis between two windows")
    rc.add_argument("metric")
    rc.add_argument("--baseline", type=_window, required=True, help="START:END")
    rc.add_argument("--current", type=_window, required=True, help="START:END")
    rc.add_argument("--dims", help="comma-separated dimension ids (default: all reachable)")
    rc.add_argument("--segment")
    rc.add_argument("--filter", action="append", help="dimension=value (repeatable)")
    rc.add_argument("--out", help="write the report (and its evidence JSON) here")
    rc.set_defaults(fn=cmd_rca)

    j = sub.add_parser("judge", help="L1 quality gate, optionally paired with an L2 scorecard")
    j.add_argument("report")
    j.add_argument("--evidence", help="evidence JSON (default: <report>.evidence.json)")
    j.add_argument("--json", action="store_true", help="machine-readable verdict")
    j.add_argument(
        "--require-evidence",
        action="store_true",
        help="fail when there is no evidence file to check numbers against",
    )
    j.add_argument(
        "--l2-review",
        help="validate a reviewer-authored L2 rubric scorecard after L1 passes",
    )
    j.set_defaults(fn=cmd_judge)

    quality = sub.add_parser("quality", help="offline data quality checks")
    quality_sub = quality.add_subparsers(dest="quality_cmd", required=True)
    drift = quality_sub.add_parser("drift", help="compare reference and current CSV cohorts")
    drift.add_argument("--reference", required=True, help="reference cohort CSV")
    drift.add_argument("--current", required=True, help="current cohort CSV")
    drift.add_argument("--columns", required=True, help="comma-separated columns to compare")
    drift.add_argument("--alpha", type=float, default=0.05, help="FDR threshold (default: 0.05)")
    drift.add_argument("--min-samples", type=int, default=30, help="minimum cohort size")
    drift.add_argument("--min-effect", type=float, default=0.1, help="minimum practical effect")
    drift.add_argument("--json", action="store_true", help="machine-readable report")
    drift.set_defaults(fn=cmd_quality_drift)
    profile = quality_sub.add_parser(
        "profile", help="check numeric bounds and robust outliers in a CSV"
    )
    profile.add_argument("--csv", required=True, help="local CSV file")
    profile.add_argument("--column", required=True, help="numeric column to check")
    profile.add_argument("--minimum", type=float, help="inclusive minimum value")
    profile.add_argument("--maximum", type=float, help="inclusive maximum value")
    profile.add_argument(
        "--outlier-z", type=float, default=6.0, help="robust MAD outlier threshold"
    )
    profile.add_argument(
        "--no-outliers", action="store_true", help="disable statistical outlier warnings"
    )
    profile.add_argument(
        "--json", action="store_true", help="machine-readable report with findings"
    )
    profile.set_defaults(fn=cmd_quality_profile)

    e = sub.add_parser(
        "eval",
        help="golden SQL/trap/RCA prompts (eval/run_eval.py; args pass through)",
        add_help=False,
    )
    e.add_argument("rest", nargs=argparse.REMAINDER)
    e.set_defaults(fn=cmd_eval)

    ea = sub.add_parser("eval-agent", help="score a live agent: resolver, SQL result match, RCA")
    ea.add_argument("--suites", default="resolver,sql,rca")
    ea.add_argument("--agent", default="spa.evals.baseline:answer", help="module:function")
    ea.add_argument("--fail-under", type=float, help="pass if every suite scores at least this")
    ea.set_defaults(fn=cmd_eval_agent)

    sc = sub.add_parser(
        "scan", help="secrets + private-name scan (scripts/scan_sensitive.py)", add_help=False
    )
    sc.add_argument("rest", nargs=argparse.REMAINDER)
    sc.set_defaults(fn=cmd_scan)

    ca = sub.add_parser("cache", help="manage the local query and schema cache")
    ca.add_argument("action", choices=["clear"])
    ca.set_defaults(fn=cmd_cache)

    nd = sub.add_parser("new-domain", help="scaffold knowledge_graph/domains/<name>/")
    nd.add_argument("name")
    nd.set_defaults(fn=cmd_new_domain)

    doc = sub.add_parser("doctor", help="check the local setup", add_help=False)
    doc.add_argument("rest", nargs=argparse.REMAINDER)
    doc.set_defaults(fn=cmd_doctor)
    return p


PASS_THROUGH = {"eval": cmd_eval, "scan": cmd_scan, "doctor": cmd_doctor}


def _format_cli_error(error: Exception) -> str:
    """Keep connection and driver messages, which can contain credentials, out of CLI output."""
    module = type(error).__module__.split(".")[0]
    if isinstance(error, OSError) or module in {"duckdb", "_duckdb", "sqlglot"}:
        return f"{type(error).__name__} (details redacted)"
    return str(error)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in PASS_THROUGH:
        # argparse.REMAINDER drops a leading `--flag`, so hand these over untouched.
        try:
            return int(PASS_THROUGH[argv[0]](argparse.Namespace(rest=argv[1:])) or 0)
        except (SpaError, OSError) as e:
            print(f"error: {_format_cli_error(e)}", file=sys.stderr)
            return 1
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args) or 0)
    except (SpaError, KeyError, ValueError, OSError) as e:
        print(f"error: {_format_cli_error(e)}", file=sys.stderr)
        return 1
    except Exception as e:  # warehouse errors (bad column, type mismatch): one line, no traceback
        if type(e).__module__.split(".")[0] in {"duckdb", "_duckdb", "sqlglot"}:
            print(f"error: {_format_cli_error(e)}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
