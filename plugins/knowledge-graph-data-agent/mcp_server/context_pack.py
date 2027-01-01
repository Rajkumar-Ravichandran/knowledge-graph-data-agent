"""Budgeted, query-aware metric context packs for MCP clients."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

OPTIONAL_SECTIONS = ("segments", "dimensions", "sql_patterns", "findings", "related")
_TOKEN = re.compile(r"[\w]+", re.UNICODE)
_QUERY_STOPWORDS = {"a", "and", "by", "for", "from", "in", "of", "the", "to", "with"}


def _rendered_chars(value: Mapping[str, Any]) -> int:
    """Count characters in the same JSON shape returned by the MCP adapter."""
    return len(json.dumps(value, indent=1, default=str))


def _set_rendered_size(value: dict[str, Any]) -> int:
    """Set a stable self-reported size, including the digits in that size field."""
    budget = value["budget"]
    for _ in range(8):
        size = _rendered_chars(value)
        if budget["used_chars"] == size:
            return size
        budget["used_chars"] = size
    return _rendered_chars(value)


def _tokens(value: Any) -> set[str]:
    if isinstance(value, Mapping):
        text = " ".join(str(part) for part in value.values())
    elif isinstance(value, list | tuple | set):
        text = " ".join(str(part) for part in value)
    else:
        text = str(value or "")
    return {token.casefold() for token in _TOKEN.findall(text.replace("_", " ").replace("-", " "))}


def _relevance(item: Any, query_tokens: set[str]) -> int:
    if not query_tokens:
        return 0
    if isinstance(item, Mapping):
        labels = _tokens([item.get("id"), item.get("title"), item.get("column")])
        details = _tokens(
            {key: value for key, value in item.items() if key not in {"id", "title", "column"}}
        )
        return 4 * len(query_tokens & labels) + len(query_tokens & details)
    return 4 * len(query_tokens & _tokens(item))


def _reference(item: Any) -> str:
    if isinstance(item, Mapping):
        return str(item.get("id", ""))
    return str(item)


def budget_metric_context(
    context: dict[str, Any], *, max_chars: int, query: str | None = None
) -> dict[str, Any]:
    """Keep the safety core intact and fit whole optional nodes under a rendered-char cap.

    Any omitted optional node remains listed in ``deferred`` and can be retrieved with
    ``kg_get_node``. The function never truncates metric, table, SQL, incident, or caveat text.
    """
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 256:
        return {"error": "max_chars must be an integer of at least 256"}
    if query is not None and not isinstance(query, str):
        return {"error": "query must be a string"}
    query_tokens = _tokens(query or "") - _QUERY_STOPWORDS

    query_tokens = _tokens(query or "") - _QUERY_STOPWORDS

    for section in OPTIONAL_SECTIONS:
        items = context.get(section, [])
        if items is None:
            continue
        if not isinstance(items, list):
            return {"error": f"{section} must be a list"}
        if any(not isinstance(item, (Mapping, str)) for item in items):
            return {"error": f"{section} items must be objects or strings"}
        references: set[str] = set()
        for index, item in enumerate(items, start=1):
            reference = item.get("id") if isinstance(item, Mapping) else item
            if not isinstance(reference, str) or not reference.strip():
                return {"error": f"{section} item {index} needs a non-empty string id"}
            if reference in references:
                return {"error": f"{section} contains duplicate id {reference!r}"}
            references.add(reference)
    result = {key: value for key, value in context.items() if key not in OPTIONAL_SECTIONS}
    deferred: dict[str, list[dict[str, str] | str]] = {}
    for section in OPTIONAL_SECTIONS:
        items = list(context.get(section) or [])
        result[section] = []
        deferred[section] = [_reference(item) for item in items]
    result["deferred"] = deferred
    result["budget"] = {
        "max_chars": max_chars,
        "used_chars": 0,
        "query_aware": bool(query_tokens),
    }

    # The minimum safe pack has every required section and references for every omitted node.
    minimum = _set_rendered_size(result)
    if minimum > max_chars:
        return {
            "error": "required metric context and deferred-node references exceed max_chars",
            "minimum_chars": minimum,
            "max_chars": max_chars,
        }

    section_items: list[tuple[str, list[Any]]] = []
    for section in OPTIONAL_SECTIONS:
        items = list(context.get(section) or [])
        items.sort(
            key=lambda item: (
                -_relevance(item, query_tokens),
                str(item.get("id", "")) if isinstance(item, Mapping) else str(item),
            )
        )
        section_items.append((section, items))

    # Prefer relevant nodes across all sections. Round index and section order break ties
    # so one large catalog cannot crowd out similarly relevant node types.
    candidates = [
        (item, section, index, _relevance(item, query_tokens))
        for section, items in section_items
        for index, item in enumerate(items)
    ]
    if query_tokens:
        candidates = [candidate for candidate in candidates if candidate[3] > 0]
    section_order = {name: index for index, (name, _) in enumerate(section_items)}
    candidates.sort(
        key=lambda entry: (
            -entry[3],
            entry[2],
            section_order[entry[1]],
            _reference(entry[0]),
        )
    )
    for item, section, _, _ in candidates:
        result[section].append(item)
        ref = _reference(item)
        deferred[section].remove(ref)
        used = _set_rendered_size(result)
        if used > max_chars:
            result[section].pop()
            deferred[section].append(ref)
            _set_rendered_size(result)

    # Recount after the final metadata mutation. A digit-boundary change can alter the length.
    used = _set_rendered_size(result)
    if used > max_chars:
        return {
            "error": "required metric context and deferred-node references exceed max_chars",
            "minimum_chars": minimum,
            "max_chars": max_chars,
        }
    return result
