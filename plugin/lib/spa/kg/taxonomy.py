"""Single source of truth for knowledge graph node types.

A node's type comes from the first directory in its path that is a key of DIR_TO_TYPE. Facet roots
(core/, methodology/, context/, log/) group directories for humans and never carry a type, so a
directory can move between facets without changing what its nodes are.

Dependency-free on purpose: the validator, the loader, hooks and CI all import it.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

DIR_TO_TYPE: dict[str, str] = {
    "metrics": "metric",
    "tables": "table",
    "segments": "segment",
    "dimensions": "dimension",
    "sql-patterns": "sql-pattern",
    "lexicon": "lexicon",
    "analysis-patterns": "analysis-pattern",
    "analytical": "analytical",
    "business-context": "business-context",
    "data-incidents": "data-incident",
    "findings": "finding",
    "entities": "entity",
    "vendors": "vendor",
    # Value catalogs (one node per value). Kept apart from `dimensions/` because every
    # `dimension` node is a group-by candidate for the SQL builder and RCA.
    "dimension-values": "dimension-value",
    "reference": "reference",
}

FACET_ROOTS = {"core", "methodology", "context", "log", "domains"}
ROOT_FILES = {"INDEX.md", "SCHEMA.md", "README.md", "TARGETS.md", "SOURCES.md"}
SKIP_PREFIX = "_"

UNIVERSAL_REQUIRED = ("id", "title", "type", "last_verified", "related")

TYPE_REQUIRED: dict[str, tuple[str, ...]] = {
    "metric": ("table", "numerator", "unit", "direction", "valid_range", "date_column"),
    "table": ("full_name", "alias", "grain", "date_column", "columns"),
    "segment": ("table", "filter"),
    "dimension": ("table", "column"),
    "sql-pattern": ("queries_tables", "computes_metrics"),
    "lexicon": ("term", "means"),
    "analysis-pattern": ("analyzes",),
    "analytical": (),
    "business-context": (),
    "data-incident": ("affects_metrics", "start", "end", "status"),
    "finding": ("finding_type", "date", "status", "metrics"),
    "entity": ("primary_table", "key"),
    "vendor": ("vendor_literal",),
    "dimension-value": ("group", "available"),
    "reference": ("reference_kind",),
}

ENUMS: dict[tuple[str, str], set[str]] = {
    ("metric", "direction"): {"higher_better", "lower_better", "neutral"},
    ("metric", "unit"): {"count", "rate", "minutes", "score", "dollars"},
    ("data-incident", "status"): {"open", "resolved", "monitoring"},
    ("finding", "status"): {"active", "superseded", "stale"},
    ("finding", "finding_type"): {"rca", "trend", "anomaly", "experiment", "data-quality"},
    ("dimension-value", "available"): {True, False},
    ("reference", "reference_kind"): {"taxonomy", "friction-point"},
}

# Canonical body headings per type; missing ones are warnings, errors under --strict.
TYPE_HEADINGS: dict[str, tuple[str, ...]] = {
    "metric": ("## Definition", "## Caveats"),
    "table": ("## Purpose", "## Caveats"),
    "sql-pattern": ("## SQL",),
    "finding": ("## Summary", "## Evidence"),
    "data-incident": ("## Impact", "## Workaround"),
    "entity": ("## Definition", "## Identifiers"),
    "vendor": ("## Profile", "## Key quirks"),
    "dimension-value": ("## Profile",),
    "reference": ("## Purpose",),
}

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]*$")


def type_for_path(rel_path: str | PurePosixPath) -> str | None:
    """Type of the node at a path relative to the KG root, or None if no typed directory."""
    for part in PurePosixPath(rel_path).parts[:-1]:
        if part in DIR_TO_TYPE:
            return DIR_TO_TYPE[part]
    return None


def is_node_path(rel_path: str | PurePosixPath) -> bool:
    p = PurePosixPath(rel_path)
    if p.suffix != ".md" or p.name in ROOT_FILES:
        return False
    return not any(part.startswith(SKIP_PREFIX) for part in p.parts)


def id_ok(node_type: str, node_id: str, stem: str) -> bool:
    """Most types require id == filename stem; findings and incidents may carry a date prefix."""
    if not ID_RE.match(node_id):
        return False
    if node_type in {"finding", "data-incident"}:
        return stem.endswith(node_id) or node_id.endswith(stem) or node_id == stem
    return node_id == stem
