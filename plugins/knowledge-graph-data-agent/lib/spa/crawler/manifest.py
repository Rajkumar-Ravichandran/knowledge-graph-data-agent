"""Crawl manifest: what was crawled, file content hashes for incremental runs, and drafts made.

Stored as JSON at `$SPA_CRAWL_MANIFEST`, default `~/.spa/crawl/crawl_manifest.json`, so crawl
state never lands in the repository. Writes are atomic (temp file + rename).
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from spa.paths import spa_home

MANIFEST_VERSION = 1
STATUSES = ("staged", "promoted", "rejected", "removed")


def default_manifest_path() -> Path:
    env = os.environ.get("SPA_CRAWL_MANIFEST")
    return Path(env) if env else spa_home() / "crawl" / "crawl_manifest.json"


@dataclass
class Artifact:
    node_id: str
    node_type: str
    change_type: str
    draft_path: str  # relative to the KG root
    target_node: str  # relative to the KG root
    source_files: list[str] = field(default_factory=list)
    status: str = "staged"


@dataclass
class CrawlRecord:
    crawl_id: str
    source: str
    ref: str
    started: str
    finished: str = ""
    stats: dict[str, Any] = field(default_factory=dict)
    artifacts: list[Artifact] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dry_run: bool = False


@dataclass
class Manifest:
    version: int = MANIFEST_VERSION
    crawls: list[CrawlRecord] = field(default_factory=list)
    files: dict[str, dict[str, str]] = field(default_factory=dict)  # source -> path -> sha
    file_fingerprints: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None) -> Manifest:
        path = Path(path or default_manifest_path())
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        crawls = []
        for c in raw.get("crawls", []):
            arts = [Artifact(**a) for a in c.pop("artifacts", [])]
            crawls.append(CrawlRecord(**c, artifacts=arts))
        return cls(
            raw.get("version", MANIFEST_VERSION),
            crawls,
            raw.get("files", {}),
            raw.get("file_fingerprints", {}),
        )

    def save(self, path: Path | None = None) -> Path:
        path = Path(path or default_manifest_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=1, sort_keys=False), encoding="utf-8")
        os.replace(tmp, path)
        return path

    def known_shas(self, source: str, fingerprint: str | None = None) -> dict[str, str]:
        known = self.files.get(source, {})
        if fingerprint is None:
            return dict(known)
        fingerprints = self.file_fingerprints.get(source, {})
        return {path: sha for path, sha in known.items() if fingerprints.get(path) == fingerprint}

    def record_files(
        self, source: str, shas: dict[str, str], fingerprint: str | None = None
    ) -> None:
        self.files.setdefault(source, {}).update(shas)
        if fingerprint is not None:
            self.file_fingerprints.setdefault(source, {}).update(
                {path: fingerprint for path in shas}
            )

    def new_crawl_id(self, today: dt.date | None = None) -> str:
        stamp = (today or dt.date.today()).isoformat()
        n = sum(1 for c in self.crawls if c.crawl_id.startswith(f"crawl-{stamp}-")) + 1
        return f"crawl-{stamp}-{n:03d}"

    def get(self, crawl_id: str) -> CrawlRecord:
        for c in self.crawls:
            if c.crawl_id == crawl_id:
                return c
        raise KeyError(f"no crawl {crawl_id!r}")

    def refresh_status(self, kg_root: Path) -> int:
        """Update artifact statuses from the filesystem. Returns how many changed."""
        kg_root = Path(kg_root)
        rejected = kg_root / "_staged" / "_rejected"
        changed = 0
        for crawl in self.crawls:
            for a in crawl.artifacts:
                if (kg_root / a.draft_path).exists():
                    status = "staged"
                elif rejected.exists() and any(rejected.rglob(f"{a.node_id}*.md")):
                    status = "rejected"
                elif (kg_root / a.target_node).exists():
                    status = "promoted"
                else:
                    status = "removed"
                if status != a.status:
                    a.status = status
                    changed += 1
        return changed

    def summary(self) -> list[dict[str, Any]]:
        rows = []
        for c in self.crawls:
            counts = {s: sum(a.status == s for a in c.artifacts) for s in STATUSES}
            rows.append(
                {
                    "crawl_id": c.crawl_id,
                    "source": c.source,
                    "ref": c.ref,
                    "started": c.started,
                    "files": c.stats.get("files_listed", 0),
                    "fetched": c.stats.get("fetched", 0),
                    "unchanged": c.stats.get("unchanged", 0),
                    "artifacts": len(c.artifacts),
                    **counts,
                    "dry_run": c.dry_run,
                    "errors": len(c.errors),
                }
            )
        return rows
