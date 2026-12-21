"""One crawl: fetch, classify, extract, stage drafts, record everything in the manifest."""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.metadata
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from spa.crawler.classify import Category, classify
from spa.crawler.extract import FileFacts, extract
from spa.crawler.fetcher import GitHubClient, fetch, source_key
from spa.crawler.generator import collect_tables, generate_drafts
from spa.crawler.manifest import Artifact, CrawlRecord, Manifest
from spa.paths import KG_ROOT


@dataclass
class CrawlReport:
    record: CrawlRecord
    facts: list[FileFacts] = field(default_factory=list)

    @property
    def artifacts(self) -> list[Artifact]:
        return self.record.artifacts


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def _transformation_fingerprint(dialect: str | None) -> str:
    """Identify code and parser settings that can change extracted KG facts."""
    crawler_dir = Path(__file__).resolve().parent
    spa_dir = crawler_dir.parent
    transform_files = (
        Path(__file__).resolve(),
        crawler_dir / "classify.py",
        crawler_dir / "extract.py",
        crawler_dir / "fetcher.py",
        crawler_dir / "generator.py",
        spa_dir / "kg" / "loader.py",
        spa_dir / "kg" / "taxonomy.py",
    )
    digest = hashlib.sha256()
    digest.update(b"spa-crawler-transform-v1\0")
    digest.update((dialect or "").strip().encode("utf-8"))
    digest.update(sys.version.encode("utf-8"))
    for dependency in ("sqlglot", "PyYAML"):
        digest.update(dependency.encode("utf-8"))
        digest.update(importlib.metadata.version(dependency).encode("utf-8"))
    for path in transform_files:
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def run_crawl(
    source: str,
    kg_root: Path | None = None,
    manifest_path: Path | None = None,
    ref: str | None = None,
    subpath: str = "",
    include: Iterable[str] | None = None,
    force: bool = False,
    dry_run: bool = False,
    max_files: int | None = None,
    dialect: str | None = None,
    client: GitHubClient | None = None,
    today: dt.date | None = None,
) -> CrawlReport:
    """Crawl `source` (a local path or a GitHub repo) and stage drafts under `kg_root`.

    Files whose content hash matches the manifest are not re-extracted unless `force`.
    With `dry_run`, nothing is written: no drafts and no manifest update.
    """
    kg_root = Path(kg_root or KG_ROOT)
    manifest = Manifest.load(manifest_path)
    key = source_key(source)
    fingerprint = _transformation_fingerprint(dialect)
    old_shas = manifest.known_shas(key)
    known = {} if force else manifest.known_shas(key, fingerprint)
    fingerprint_invalidated = sum(1 for path in old_shas if path not in known)
    record = CrawlRecord(manifest.new_crawl_id(today), key, "", _now(), dry_run=dry_run)
    report = CrawlReport(record)
    fetched = fetch(source, ref, known, include, subpath, max_files, client)
    record.ref = fetched.ref

    categories: Counter[str] = Counter()
    cacheable_paths: set[str] = set()
    for f in fetched.files:
        if f.content is None:
            continue
        category = classify(f.path, f.content)
        categories[category.value] += 1
        if category == Category.SKIP:
            cacheable_paths.add(f.path)
            continue
        try:
            facts = extract(f.path, f.content, category, dialect)
        except Exception as e:  # one bad file must not abort the crawl
            # Extractor exceptions may include snippets from untrusted source files.
            record.errors.append(f"{f.path}: extraction failed ({type(e).__name__})")
            continue
        cacheable_paths.add(f.path)
        report.facts.append(facts)
        if facts.config and facts.config.error:
            record.errors.append(f"{f.path}: {facts.config.error}")

    if not dry_run:
        record.artifacts = generate_drafts(report.facts, kg_root, key, today)
    record.stats = {
        "files_listed": len(fetched.files) + fetched.skipped_filtered,
        "fetched": sum(f.content is not None for f in fetched.files),
        "unchanged": fetched.skipped_unchanged,
        "filtered": fetched.skipped_filtered,
        "fingerprint_invalidated": fingerprint_invalidated,
        "by_category": dict(sorted(categories.items())),
        "tables_seen": len(collect_tables(report.facts)),
        "sql_parse_fallbacks": sum(f.sql.parse_errors for f in report.facts if f.sql),
        "bytes": sum(f.size for f in fetched.files if f.content is not None),
        "api_calls": fetched.api_calls,
    }
    record.finished = _now()
    if not dry_run:
        # A fetch result can contain listed files that were not read because of
        # max_files. Record only files that reached classification and were safe
        # to cache. Failed extraction remains stale and is retried next time.
        manifest.record_files(
            key,
            {f.path: f.sha for f in fetched.files if f.path in cacheable_paths},
            fingerprint=fingerprint,
        )
        manifest.crawls.append(record)
        manifest.save(manifest_path)
    return report
