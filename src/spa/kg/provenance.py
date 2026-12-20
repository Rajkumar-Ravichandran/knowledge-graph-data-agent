"""Audit source citations in a knowledge graph without changing its content."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from spa.kg.loader import Graph, Node

SOURCE_ID_RE = re.compile(r"\bsrc-[a-z0-9]+(?:-[a-z0-9]+)*\b")
REGISTRY_ROW_RE = re.compile(r"^\|\s*`(src-[a-z0-9]+(?:-[a-z0-9]+)*)`\s*\|")
SOURCE_SECTION_RE = re.compile(r"(?ms)^## Source\s*\n(.*?)(?=^##\s|\Z)")


@dataclass
class ProvenanceReport:
    """Citation coverage for the live nodes in one graph."""

    registered_sources: set[str] = field(default_factory=set)
    total_nodes: int = 0
    cited_by_type: dict[str, int] = field(default_factory=dict)
    total_by_type: dict[str, int] = field(default_factory=dict)
    missing_citations: list[str] = field(default_factory=list)
    unknown_citations: list[tuple[str, str]] = field(default_factory=list)

    @property
    def cited_nodes(self) -> int:
        return self.total_nodes - len(self.missing_citations)


@dataclass(frozen=True)
class SourceImpactNode:
    """One live graph node that cites a registered source."""

    id: str
    type: str
    last_verified: str | None
    path: str


def _registered_source_ids(path: Path) -> set[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read source registry {path}: {exc}") from exc
    registered: set[str] = set()
    for line in text.splitlines():
        match = REGISTRY_ROW_RE.match(line)
        if match is None:
            continue
        source_id = match.group(1)
        if source_id in registered:
            raise ValueError(f"duplicate source id {source_id!r} in {path}")
        registered.add(source_id)
    if not registered:
        raise ValueError(f"source registry {path} has no source entries")
    return registered


def _source_ids(node: Node) -> set[str]:
    """Read citations only from the dedicated Source section."""
    sections = SOURCE_SECTION_RE.findall(node.body)
    return {source_id for section in sections for source_id in SOURCE_ID_RE.findall(section)}


def audit_provenance(graph: Graph) -> ProvenanceReport:
    """Measure source citation coverage and report references missing from SOURCES.md."""
    registered = _registered_source_ids(graph.root / "SOURCES.md")
    report = ProvenanceReport(registered_sources=registered, total_nodes=len(graph.nodes))
    cited_counts: dict[str, int] = defaultdict(int)

    for node in graph.nodes.values():
        report.total_by_type[node.type] = report.total_by_type.get(node.type, 0) + 1
        ids = _source_ids(node)
        path = node.path.relative_to(graph.root).as_posix()
        registered_ids = ids & registered
        if not registered_ids:
            report.missing_citations.append(path)
        else:
            cited_counts[node.type] += 1
        report.unknown_citations.extend((path, source_id) for source_id in sorted(ids - registered))

    report.cited_by_type = dict(cited_counts)
    report.total_by_type = dict(report.total_by_type)
    report.missing_citations.sort()
    report.unknown_citations.sort()
    return report


def source_impact(graph: Graph, source_id: str) -> list[SourceImpactNode]:
    """List live nodes that cite a registered source, in stable ID order."""
    registered = _registered_source_ids(graph.root / "SOURCES.md")
    if source_id not in registered:
        raise ValueError(f"source id {source_id!r} is not registered in SOURCES.md")

    affected = [
        SourceImpactNode(
            id=node.id,
            type=node.type,
            last_verified=(
                str(node.get("last_verified")) if node.get("last_verified") is not None else None
            ),
            path=node.path.relative_to(graph.root).as_posix(),
        )
        for node in graph.nodes.values()
        if source_id in _source_ids(node)
    ]
    return sorted(affected, key=lambda item: (item.id, item.path))
