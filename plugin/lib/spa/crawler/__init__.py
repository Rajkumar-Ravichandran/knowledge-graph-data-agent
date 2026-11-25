"""Crawl a repository (local path or public GitHub) and propose knowledge graph drafts.

    from spa.crawler import run_crawl
    report = run_crawl("path/to/pipelines")           # or "owner/repo"

Pipeline: `fetcher` lists files (skipping unchanged ones by content hash), `classify` picks an
extractor, `extract` pulls tables/columns/filters/config rules/doc facts, `generator` writes
staged drafts, and `manifest` records the crawl for incremental re-runs and the dashboard.
"""

from spa.crawler.crawl import CrawlReport, run_crawl
from spa.crawler.manifest import Manifest, default_manifest_path

__all__ = ["CrawlReport", "Manifest", "default_manifest_path", "run_crawl"]
