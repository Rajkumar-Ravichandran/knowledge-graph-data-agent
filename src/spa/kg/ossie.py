"""Export the supported KGA semantic graph as an Apache Ossie YAML model."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import sqlglot
import yaml
from sqlglot import exp

from spa.errors import SpaError
from spa.kg.loader import Graph, Node

OSSIE_VERSION = "0.3.0.dev0"
KGA_EXTENSION = "Rajkumar-Ravichandran/knowledge-graph-data-agent"


def _extension(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"vendor_name": KGA_EXTENSION, "data": data}] if data else []


def _source_heading(body: str, heading: str) -> str | None:
    match = re.search(
        rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", body, flags=re.M | re.S
    )
    if not match:
        return None
    text = re.sub(r"\s+", " ", match.group(1)).strip()
    return text or None


def _grain_key(node: Node) -> str | None:
    grain = node.get("grain")
    if not isinstance(grain, str):
        return None
    match = re.fullmatch(r"\s*one row per\s+([A-Za-z_][A-Za-z0-9_]*)\s*", grain, re.I)
    return match.group(1) if match else None


def _metric_expression(metric: Node, table: Node) -> str:
    numerator = metric.get("numerator")
    denominator = metric.get("denominator")
    if not isinstance(numerator, str) or not numerator.strip():
        raise SpaError(f"metric {metric.id!r} has no numerator expression")
    expression = f"({numerator}) / ({denominator})" if denominator else numerator
    try:
        parsed = sqlglot.parse_one(expression, read="duckdb")
    except sqlglot.errors.SqlglotError as exc:
        raise SpaError(f"metric {metric.id!r} has an unsupported SQL expression: {exc}") from exc
    alias = table.get("alias")
    columns = table.get("columns")
    if not isinstance(columns, dict):
        raise SpaError(f"table {table.id!r} has no column map")
    for column in parsed.find_all(exp.Column):
        if column.table and column.table != alias:
            raise SpaError(
                f"metric {metric.id!r} references table alias {column.table!r}; "
                "only its owning table can be exported"
            )
        if column.name not in columns:
            raise SpaError(
                f"metric {metric.id!r} references undeclared column {column.name!r}"
            )
        column.set("table", None)
    return parsed.sql(dialect="duckdb")


def _split_join_condition(condition: str) -> list[tuple[exp.Column, exp.Column]] | None:
    try:
        parsed = sqlglot.parse_one(condition, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None

    equalities: list[tuple[exp.Column, exp.Column]] = []

    def visit(node: exp.Expression) -> bool:
        if isinstance(node, exp.And):
            return visit(node.this) and visit(node.expression)
        if not isinstance(node, exp.EQ):
            return False
        if not isinstance(node.this, exp.Column) or not isinstance(node.expression, exp.Column):
            return False
        equalities.append((node.this, node.expression))
        return True

    return equalities if visit(parsed) else None


def _relationships(tables: list[Node]) -> tuple[list[dict[str, Any]], list[str]]:
    by_id = {node.id: node for node in tables}
    by_alias = {
        str(node.get("alias")): node
        for node in tables
        if isinstance(node.get("alias"), str) and node.get("alias")
    }
    pairs: dict[tuple[tuple[str, str], tuple[str, str]], dict[str, Any]] = {}
    warnings: list[str] = []
    for source in tables:
        joins = source.get("joins") or []
        if not isinstance(joins, list):
            warnings.append(f"table {source.id}: joins are not a list")
            continue
        for join in joins:
            if not isinstance(join, dict):
                warnings.append(f"table {source.id}: skipped a malformed join")
                continue
            target = by_id.get(str(join.get("table", "")))
            condition = join.get("condition")
            if target is None or not isinstance(condition, str):
                warnings.append(f"table {source.id}: skipped a join with an unknown target or condition")
                continue
            equality_pairs = _split_join_condition(condition)
            if not equality_pairs:
                warnings.append(f"table {source.id}: skipped unsupported join {condition!r}")
                continue
            resolved: list[tuple[tuple[str, str], tuple[str, str]]] = []
            for left, right in equality_pairs:
                left_node = by_alias.get(left.table)
                right_node = by_alias.get(right.table)
                if {getattr(left_node, "id", None), getattr(right_node, "id", None)} != {
                    source.id,
                    target.id,
                }:
                    resolved = []
                    break
                left_key = (left_node.id, left.name)
                right_key = (right_node.id, right.name)
                resolved.append((left_key, right_key))
            if not resolved:
                warnings.append(f"table {source.id}: skipped join with unresolved aliases {condition!r}")
                continue
            for left_key, right_key in resolved:
                left_table, right_table = by_id[left_key[0]], by_id[right_key[0]]
                for node, key in ((left_table, left_key[1]), (right_table, right_key[1])):
                    columns = node.get("columns")
                    if not isinstance(columns, dict) or key not in columns:
                        warnings.append(
                            f"table {source.id}: skipped join with undeclared column {key!r}"
                        )
                        break
                else:
                    endpoints = tuple(sorted((left_key, right_key)))
                    pairs[endpoints] = {"left": endpoints[0], "right": endpoints[1]}

    relationships: list[dict[str, Any]] = []
    for (left, right), _ in sorted(pairs.items()):
        left_table, right_table = by_id[left[0]], by_id[right[0]]
        left_unique = _grain_key(left_table) == left[1]
        right_unique = _grain_key(right_table) == right[1]
        if left_unique and right_unique:
            cardinality = "OneToOne"
        elif left_unique:
            cardinality = "OneToMany"
        elif right_unique:
            cardinality = "ManyToOne"
        else:
            warnings.append(
                f"join {left[0]}.{left[1]} = {right[0]}.{right[1]} has no declared unique side; "
                "it remains in the KGA extension"
            )
            continue
        relationships.append(
            {
                "name": f"{left[0]}_{left[1]}_to_{right[0]}_{right[1]}",
                "from": left[0],
                "to": right[0],
                "from_columns": [left[1]],
                "to_columns": [right[1]],
                "cardinality": cardinality,
            }
        )
    return relationships, sorted(set(warnings))


def build_ossie_document(graph: Graph) -> tuple[dict[str, Any], list[str]]:
    """Build the explicitly supported Ossie subset without silently dropping KGA policy."""
    if graph.errors:
        raise SpaError("cannot export an invalid knowledge graph")
    tables = graph.of_type("table")
    metrics = graph.of_type("metric")
    if not tables:
        raise SpaError("cannot export an empty graph: no table nodes were found")
    datasets: list[dict[str, Any]] = []
    for table in tables:
        columns = table.get("columns")
        if not isinstance(columns, dict) or not columns:
            raise SpaError(f"table {table.id!r} has no declared columns")
        dataset: dict[str, Any] = {
            "name": table.id,
            "source": table.get("full_name", table.id),
            "description": _source_heading(table.body, "Purpose") or table.title,
            "fields": [],
        }
        key = _grain_key(table)
        if key in columns:
            dataset["primary_key"] = [key]
        date_column = table.get("date_column")
        if isinstance(date_column, str):
            date_name = date_column.rsplit(".", 1)[-1]
            if date_name in columns:
                dataset["fields"].append(
                    {
                        "name": date_name,
                        "expression": {"sql": date_name},
                        "description": columns[date_name],
                        "dimension": {"is_time": True},
                    }
                )
        for name, description in columns.items():
            if not isinstance(name, str) or not name:
                raise SpaError(f"table {table.id!r} contains an invalid column name")
            if isinstance(date_column, str) and name == date_column.rsplit(".", 1)[-1]:
                continue
            field: dict[str, Any] = {"name": name, "expression": {"sql": name}}
            if isinstance(description, str) and description.strip():
                field["description"] = description.strip()
            dataset["fields"].append(field)
        dataset["fields"].sort(key=lambda item: item["name"])
        ext_data = {
            key: table.get(key)
            for key in (
                "alias",
                "grain",
                "date_column",
                "mandatory_filters",
                "known_literals",
                "joins",
                "refresh",
                "freshness_column",
                "related",
            )
            if table.get(key) is not None
        }
        if ext_data:
            dataset["nonportable_extensions"] = _extension(ext_data)
        datasets.append(dataset)

    datasets_by_name = {item["name"]: item for item in datasets}
    for metric in metrics:
        table_id = metric.get("table")
        dataset = datasets_by_name.get(str(table_id))
        table = next((node for node in tables if node.id == table_id), None)
        if dataset is None or table is None:
            raise SpaError(f"metric {metric.id!r} references an unknown table")
        unit = metric.get("unit")
        data_type = "Integer" if unit == "count" else "Decimal"
        item: dict[str, Any] = {
            "name": metric.id,
            "expression": {"sql": _metric_expression(metric, table)},
            "description": _source_heading(metric.body, "Definition") or metric.title,
            "datatype": data_type,
        }
        aliases = metric.get("aliases")
        if isinstance(aliases, list) and aliases:
            item["ai_context"] = {"synonyms": [str(alias) for alias in aliases]}
        ext_data = {
            key: metric.get(key)
            for key in (
                "numerator",
                "denominator",
                "volume",
                "unit",
                "direction",
                "valid_range",
                "typical_range",
                "min_volume",
                "date_column",
                "related",
            )
            if metric.get(key) is not None
        }
        if ext_data:
            item["nonportable_extensions"] = _extension(ext_data)
        dataset.setdefault("metrics", []).append(item)
    for dataset in datasets:
        if "metrics" in dataset:
            dataset["metrics"].sort(key=lambda item: item["name"])

    relationships, warnings = _relationships(tables)
    document = {
        "version": OSSIE_VERSION,
        "name": "service_performance",
        "description": "Semantic model exported from the Service Performance Data Agent knowledge graph.",
        "ai_context": {
            "instructions": (
                "KGA query safeguards are preserved in vendor extensions. A consumer that ignores "
                "those extensions does not enforce mandatory filters or known-literal checks."
            )
        },
        "datasets": datasets,
        "relationships": relationships,
    }
    if warnings:
        document["nonportable_extensions"] = _extension({"export_warnings": warnings})
    return document, warnings


def export_ossie(graph: Graph, output_path: str | Path) -> dict[str, Any]:
    """Write a new Ossie YAML file without following symlinks or replacing an existing file."""
    document, warnings = build_ossie_document(graph)
    serialized = yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=100)
    output = Path(output_path).expanduser().absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError as exc:
        raise SpaError(f"Ossie export already exists: {output}") from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(serialized)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        raise SpaError(f"cannot write Ossie export to {output}: {exc}") from exc
    return {
        "path": str(output),
        "version": OSSIE_VERSION,
        "dataset_count": len(document["datasets"]),
        "metric_count": sum(len(dataset.get("metrics", [])) for dataset in document["datasets"]),
        "relationship_count": len(document["relationships"]),
        "warning_count": len(warnings),
        "warnings": warnings,
    }
