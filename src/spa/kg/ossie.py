"""Export the supported KGA semantic graph as an Apache Ossie YAML model."""

from __future__ import annotations

import datetime as dt
import os
import re
import uuid
from pathlib import Path
from typing import Any

import sqlglot
import yaml
from sqlglot import exp

from spa.errors import SpaError
from spa.kg.loader import Graph, Node, load_graph
from spa.paths import KG_ROOT

OSSIE_VERSION = "0.3.0.dev0"
KGA_EXTENSION = "Rajkumar-Ravichandran/knowledge-graph-data-agent"


def _extension(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"vendor_name": KGA_EXTENSION, "data": data}] if data else []


def _source_heading(body: str, heading: str) -> str | None:
    match = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", body, flags=re.M | re.S)
    if not match:
        return None
    text = re.sub(r"\s+", " ", match.group(1)).strip()
    return text or None


def _grain_keys(node: Node) -> tuple[str, ...] | None:
    grain = node.get("grain")
    if not isinstance(grain, str):
        return None
    primary_grain = grain.split(";", 1)[0]
    match = re.fullmatch(r"\s*one row per\s+(.+?)\s*", primary_grain, re.I)
    if not match:
        return None
    keys = tuple(re.split(r"\s*,\s*|\s+and\s+", match.group(1), flags=re.I))
    if not keys or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) for key in keys):
        return None
    if len(set(keys)) != len(keys):
        return None
    return keys


def _declared_unique_keys(node: Node) -> set[frozenset[str]]:
    """Return valid declared keys for relationship cardinality inference."""
    columns = node.get("columns")
    if not isinstance(columns, dict):
        return set()
    valid_names = {name.casefold() for name in columns if isinstance(name, str)}
    keys: set[frozenset[str]] = set()
    grain = _grain_keys(node)
    if grain is not None and {name.casefold() for name in grain} <= valid_names:
        keys.add(frozenset(name.casefold() for name in grain))
    raw_keys = node.get("unique_keys")
    if isinstance(raw_keys, list):
        for key in raw_keys:
            normalized = _normalize_unique_key(key, columns)
            if normalized is not None:
                keys.add(frozenset(name.casefold() for name in normalized))
    return keys


def _normalize_unique_key(value: Any, columns: dict[str, Any]) -> list[str] | None:
    if not isinstance(value, list) or not value:
        return None
    by_casefold = {name.casefold(): name for name in columns if isinstance(name, str)}
    if any(not isinstance(name, str) or name.casefold() not in by_casefold for name in value):
        return None
    normalized = [by_casefold[name.casefold()] for name in value]
    return normalized if len({name.casefold() for name in normalized}) == len(normalized) else None


def _valid_unique_key(value: Any, columns: dict[str, Any]) -> bool:
    return _normalize_unique_key(value, columns) is not None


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
            raise SpaError(f"metric {metric.id!r} references undeclared column {column.name!r}")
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


def _has_join_pairs(
    joins: list[Any], source: Node, target: Node, expected: list[tuple[str, str]]
) -> bool:
    """Match a KGA join by table and equality pairs, independent of operand order."""
    source_alias = source.get("alias")
    target_alias = target.get("alias")
    for join in joins:
        if not isinstance(join, dict) or join.get("table") != target.id:
            continue
        condition = join.get("condition")
        if not isinstance(condition, str):
            continue
        parsed_pairs = _split_join_condition(condition)
        if parsed_pairs is None or len(parsed_pairs) != len(expected):
            continue
        normalized: list[tuple[str, str]] = []
        for left, right in parsed_pairs:
            if left.table == source_alias and right.table == target_alias:
                normalized.append((left.name, right.name))
            elif left.table == target_alias and right.table == source_alias:
                normalized.append((right.name, left.name))
            else:
                normalized = []
                break
        if len(normalized) == len(expected) and set(normalized) == set(expected):
            return True
    return False


def _relationships(tables: list[Node]) -> tuple[list[dict[str, Any]], list[str]]:
    by_id = {node.id: node for node in tables}
    by_alias = {
        str(node.get("alias")): node
        for node in tables
        if isinstance(node.get("alias"), str) and node.get("alias")
    }
    joins_by_key: set[tuple[str, str, tuple[tuple[str, str], ...]]] = set()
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
                warnings.append(
                    f"table {source.id}: skipped a join with an unknown target or condition"
                )
                continue
            equality_pairs = _split_join_condition(condition)
            if not equality_pairs:
                warnings.append(f"table {source.id}: skipped unsupported join {condition!r}")
                continue
            resolved: list[tuple[str, str]] = []
            for left, right in equality_pairs:
                left_node = by_alias.get(left.table)
                right_node = by_alias.get(right.table)
                if {getattr(left_node, "id", None), getattr(right_node, "id", None)} != {
                    source.id,
                    target.id,
                }:
                    resolved = []
                    break
                resolved.append((left.name, right.name))
            if not resolved:
                warnings.append(
                    f"table {source.id}: skipped join with unresolved aliases {condition!r}"
                )
                continue
            canonical_tables = tuple(sorted((source.id, target.id)))
            canonical_pairs: list[tuple[str, str]] = []
            invalid_column = False
            for left_name, right_name in resolved:
                left_table, right_table = source, target
                left_key, right_key = left_name, right_name
                if source.id != canonical_tables[0]:
                    left_table, right_table = target, source
                    left_key, right_key = right_name, left_name
                for node, key in ((left_table, left_key), (right_table, right_key)):
                    columns = node.get("columns")
                    if not isinstance(columns, dict) or key not in columns:
                        warnings.append(
                            f"table {source.id}: skipped join with undeclared column {key!r}"
                        )
                        invalid_column = True
                        break
                if invalid_column:
                    break
                canonical_pairs.append((left_key, right_key))
            if invalid_column:
                continue
            ordered_pairs = tuple(sorted(set(canonical_pairs)))
            if len(ordered_pairs) != len(resolved):
                warnings.append(f"table {source.id}: skipped join with duplicate key pairs")
                continue
            key = (canonical_tables[0], canonical_tables[1], ordered_pairs)
            joins_by_key.add(key)

    relationships: list[dict[str, Any]] = []
    for from_id, to_id, column_pairs in sorted(joins_by_key):
        from_table, to_table = by_id[from_id], by_id[to_id]
        from_columns = [pair[0] for pair in column_pairs]
        to_columns = [pair[1] for pair in column_pairs]
        from_unique = frozenset(name.casefold() for name in from_columns) in _declared_unique_keys(
            from_table
        )
        to_unique = frozenset(name.casefold() for name in to_columns) in _declared_unique_keys(
            to_table
        )
        if from_unique and to_unique:
            cardinality = "OneToOne"
        elif to_unique:
            cardinality = "ManyToOne"
        elif from_unique:
            cardinality = "OneToMany"
        else:
            warnings.append(
                f"join {from_id}.{','.join(from_columns)} = {to_id}.{','.join(to_columns)} "
                "has no declared unique side; "
                "it remains in the KGA extension"
            )
            continue
        relationships.append(
            {
                "name": f"{from_id}_{'_'.join(from_columns)}_to_{to_id}_{'_'.join(to_columns)}",
                "from": from_id,
                "to": to_id,
                "from_columns": from_columns,
                "to_columns": to_columns,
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
    warnings: list[str] = []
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
        keys = _grain_keys(table)
        normalized_primary_key = (
            _normalize_unique_key(list(keys), columns) if keys is not None else None
        )
        if normalized_primary_key is not None:
            dataset["primary_key"] = normalized_primary_key
        declared_unique_keys = table.get("unique_keys")
        if declared_unique_keys is not None:
            if not isinstance(declared_unique_keys, list):
                warnings.append(f"table {table.id}: skipped malformed unique_keys metadata")
            else:
                valid_unique_keys = []
                for index, key in enumerate(declared_unique_keys, start=1):
                    if _valid_unique_key(key, columns):
                        valid_unique_keys.append(_normalize_unique_key(key, columns) or key)
                    else:
                        warnings.append(
                            f"table {table.id}: skipped invalid unique key definition {index}"
                        )
                if valid_unique_keys:
                    dataset["unique_keys"] = valid_unique_keys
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

    relationships, relationship_warnings = _relationships(tables)
    warnings.extend(relationship_warnings)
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


def _unique_yaml_load(text: str) -> Any:
    """Load YAML while rejecting duplicate keys instead of silently taking the last value."""

    class UniqueLoader(yaml.SafeLoader):
        pass

    def mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
        result = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in result:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            result[key] = loader.construct_object(value_node, deep=deep)
        return result

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return yaml.load(text, Loader=UniqueLoader)


def _checked_kga_extension(
    item: dict[str, Any], label: str, supported_keys: set[str]
) -> dict[str, Any]:
    extensions = item.get("nonportable_extensions", [])
    if not isinstance(extensions, list):
        raise SpaError(f"{label} nonportable_extensions must be a list; nothing was staged")
    kga_data: list[dict[str, Any]] = []
    for extension in extensions:
        if (
            not isinstance(extension, dict)
            or not isinstance(extension.get("vendor_name"), str)
            or not isinstance(extension.get("data"), dict)
        ):
            raise SpaError(f"{label} has a malformed nonportable extension; nothing was staged")
        if extension["vendor_name"] != KGA_EXTENSION:
            raise SpaError(
                f"{label} has an unsupported nonportable extension that KGA cannot preserve; "
                "nothing was staged"
            )
        kga_data.append(extension["data"])
    if len(kga_data) > 1:
        raise SpaError(f"{label} has multiple KGA extensions; nothing was staged")
    data = kga_data[0] if kga_data else {}
    unknown = sorted(set(data) - supported_keys)
    if unknown:
        raise SpaError(
            f"{label} has unsupported KGA extension keys "
            + ", ".join(unknown)
            + "; nothing was staged"
        )
    return data


def _safe_id(value: object, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", value):
        raise SpaError(f"{label} must be a lowercase KGA node id: {value!r}")
    return value


def _canonical_key(value: Any, fields: dict[str, str], label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise SpaError(f"{label} must be a non-empty list of dataset fields")
    resolved: list[str] = []
    for field in value:
        if not isinstance(field, str) or field.casefold() not in fields:
            raise SpaError(f"{label} references an undeclared dataset field {field!r}")
        resolved.append(fields[field.casefold()])
    if len({field.casefold() for field in resolved}) != len(resolved):
        raise SpaError(f"{label} repeats a dataset field")
    return resolved


def _stage_import_batch(
    prepared: list[tuple[dict[str, Any], str, str, str, str]],
    root: str | Path | None,
    label: str,
) -> list[str]:
    """Stage one OSSIE import as a batch and remove only drafts from a failed batch."""
    from spa.kg import review

    kg_root = Path(root or KG_ROOT)
    batch_marker = f" [ossie-import:{uuid.uuid4().hex}]"
    staged: list[str] = []
    try:
        for meta, body, target, change_type, evidence in prepared:
            path = review.stage(
                meta, body, target, change_type, f"{evidence}{batch_marker}", kg_root
            )
            staged.append(str(path))
    except Exception as exc:
        rollback_errors: list[str] = []
        try:
            for draft in review.list_drafts(kg_root):
                if draft.staging.get("evidence", "").endswith(batch_marker):
                    relative = draft.path.relative_to(review.staged_dir(kg_root))
                    try:
                        review._unlink_relative_file(kg_root, Path("_staged") / relative)
                    except Exception as rollback_error:
                        rollback_errors.append(f"{draft.id}: {rollback_error}")
        except Exception as rollback_error:
            rollback_errors.append(str(rollback_error))
        if rollback_errors:
            raise SpaError(
                f"{label} failed and rollback was incomplete: " + "; ".join(rollback_errors)
            ) from exc
        if isinstance(exc, (OSError, ValueError)):
            raise SpaError(f"{label} failed; drafts from this batch were removed: {exc}") from exc
        raise
    return staged


def import_ossie_drafts(input_path: str | Path, root: str | Path | None = None) -> dict[str, Any]:
    """Stage lossless table and KGA metric imports for human review.

    Computed fields and model-scoped metrics cannot map to KGA table columns or metrics
    without changing their meaning. Relationships are reported for manual review because
    the current approval flow cannot validate a set of mutually dependent staged tables.
    """
    from spa.kg import review

    source = Path(input_path).expanduser()
    try:
        document = _unique_yaml_load(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, TypeError, yaml.YAMLError) as exc:
        raise SpaError(f"cannot read OSSIE model: {exc}") from exc
    if not isinstance(document, dict) or document.get("version") != OSSIE_VERSION:
        raise SpaError(f"OSSIE import supports version {OSSIE_VERSION!r} only")
    datasets = document.get("datasets")
    if not isinstance(datasets, list) or not datasets:
        raise SpaError("OSSIE model must contain a non-empty datasets list")
    if document.get("metrics"):
        raise SpaError("model-scoped OSSIE metrics need manual KGA modeling; nothing was staged")

    graph = load_graph(root)
    existing_ids = set(graph.nodes)
    existing_ids.update(draft.id for draft in review.list_drafts(root))
    prepared: list[tuple[dict[str, Any], str, str]] = []
    ids: set[str] = set()
    warnings: list[str] = []
    if document.get("ai_context"):
        warnings.append("model ai_context was not mapped to KGA fields")
    if "nonportable_extensions" in document:
        _checked_kga_extension(document, "model", set())
    for dataset in datasets:
        if not isinstance(dataset, dict):
            raise SpaError("each OSSIE dataset must be a mapping; nothing was staged")
        node_id = _safe_id(dataset.get("name"), "dataset name")
        if node_id in ids or node_id in existing_ids:
            raise SpaError(f"dataset id {node_id!r} already exists; nothing was staged")
        ids.add(node_id)
        table_source = dataset.get("source")
        if not isinstance(table_source, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_$]*(?:\.[A-Za-z_][A-Za-z0-9_$]*)*", table_source
        ):
            raise SpaError(
                f"dataset {node_id!r} needs a simple qualified table source; nothing was staged"
            )
        fields = dataset.get("fields")
        if not isinstance(fields, list) or not fields:
            raise SpaError(f"dataset {node_id!r} needs fields; nothing was staged")
        columns: dict[str, str] = {}
        for field in fields:
            if not isinstance(field, dict):
                raise SpaError(f"dataset {node_id!r} has a malformed field; nothing was staged")
            field_name = field.get("name")
            expression = field.get("expression")
            sql = expression.get("sql") if isinstance(expression, dict) else None
            if (
                not isinstance(field_name, str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field_name)
                or sql != field_name
            ):
                raise SpaError(
                    f"dataset {node_id!r} has a computed or invalid field; nothing was staged"
                )
            if any(existing.casefold() == field_name.casefold() for existing in columns):
                raise SpaError(f"dataset {node_id!r} repeats field {field_name!r}")
            description = field.get("description", "")
            columns[field_name] = description if isinstance(description, str) else ""
        known_table_extension_keys = {
            "alias",
            "grain",
            "date_column",
            "mandatory_filters",
            "known_literals",
            "joins",
            "refresh",
            "freshness_column",
            "related",
        }
        extension = _checked_kga_extension(
            dataset, f"dataset {node_id}", known_table_extension_keys
        )
        fields_by_casefold = {name.casefold(): name for name in columns}
        primary_key_value = dataset.get("primary_key", [])
        if primary_key_value == []:
            primary_key: list[str] = []
        else:
            primary_key = _canonical_key(
                primary_key_value, fields_by_casefold, f"dataset {node_id!r} primary_key"
            )
        unique_key_values = dataset.get("unique_keys", [])
        if not isinstance(unique_key_values, list):
            raise SpaError(f"dataset {node_id!r} unique_keys must be a list; nothing was staged")
        unique_keys: list[list[str]] = []
        for index, key in enumerate(unique_key_values, start=1):
            unique_keys.append(
                _canonical_key(key, fields_by_casefold, f"dataset {node_id!r} unique_keys[{index}]")
            )
        meta: dict[str, Any] = {
            "id": node_id,
            "title": str(dataset.get("description") or node_id),
            "type": "table",
            "last_verified": dt.date.today().isoformat(),
            "related": [],
            "full_name": table_source,
            "alias": re.sub(r"[^a-z0-9]", "", node_id)[:3] or "tbl",
            "grain": "one row per " + ", ".join(primary_key)
            if primary_key
            else "review imported row grain",
            "columns": columns,
            "mandatory_filters": [],
            "known_literals": {},
            "joins": [],
        }
        if unique_keys:
            meta["unique_keys"] = unique_keys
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
        ):
            if key in extension:
                meta[key] = extension[key]
        if dataset.get("ai_context"):
            warnings.append(f"dataset {node_id}: ai_context was not mapped to KGA fields")
        for field in fields:
            if "nonportable_extensions" in field:
                _checked_kga_extension(field, f"dataset {node_id} field {field['name']}", set())
            dimension = field.get("dimension")
            if isinstance(dimension, dict) and dimension.get("is_time") is True:
                meta.setdefault("date_column", field["name"])
            supported_field_keys = {
                "name",
                "expression",
                "dimension",
                "label",
                "display_name",
                "description",
                "datatype",
                "ai_context",
                "extended_metadata",
                "nonportable_extensions",
            }
            unmapped_field_keys = sorted(set(field) - supported_field_keys)
            unmapped_field_keys.extend(
                set(field)
                & {"datatype", "ai_context", "display_name", "extended_metadata", "label"}
            )
            if isinstance(dimension, dict) and (
                dimension.get("is_time") is not True or set(dimension) != {"is_time"}
            ):
                unmapped_field_keys.append("dimension")
            expression = field.get("expression")
            if isinstance(expression, dict) and set(expression) - {"sql"}:
                unmapped_field_keys.extend(
                    "expression." + key for key in sorted(set(expression) - {"sql"})
                )
            if unmapped_field_keys:
                warnings.append(
                    f"dataset {node_id}: field {field['name']} metadata was not mapped: "
                    + ", ".join(sorted(set(unmapped_field_keys)))
                )
        body = f"## Purpose\n\n{dataset.get('description') or 'Imported semantic dataset.'}\n\n"
        body += (
            "## Caveats\n\n- Review source, grain, filters, and field meanings before approval.\n"
        )
        prepared.append((meta, body, f"core/tables/{node_id}.md"))

        metrics = dataset.get("metrics", [])
        if not isinstance(metrics, list):
            raise SpaError(f"dataset {node_id!r} metrics must be a list; nothing was staged")
        for metric in metrics:
            if not isinstance(metric, dict):
                raise SpaError(f"dataset {node_id!r} has a malformed metric; nothing was staged")
            metric_id = _safe_id(metric.get("name"), "metric name")
            if metric_id in ids or metric_id in existing_ids:
                raise SpaError(f"metric id {metric_id!r} already exists; nothing was staged")
            ids.add(metric_id)
            known_metric_extension_keys = {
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
            }
            metric_ext = _checked_kga_extension(
                metric, f"metric {metric_id}", known_metric_extension_keys
            )
            if not isinstance(metric_ext.get("numerator"), str):
                raise SpaError(
                    f"metric {metric_id!r} lacks KGA formula metadata; nothing was staged"
                )
            unmapped_metric_keys = sorted(
                set(metric)
                & {
                    "datatype",
                    "ai_context",
                    "display_name",
                    "extended_metadata",
                    "nonportable_dialects",
                }
            )
            if unmapped_metric_keys:
                warnings.append(
                    f"metric {metric_id}: metadata was not mapped: "
                    + ", ".join(unmapped_metric_keys)
                )
            metric_meta = {
                "id": metric_id,
                "title": str(metric.get("description") or metric_id),
                "type": "metric",
                "last_verified": dt.date.today().isoformat(),
                "related": [],
                "table": node_id,
            }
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
            ):
                if key in metric_ext:
                    metric_meta[key] = metric_ext[key]
            metric_body = (
                f"## Definition\n\n{metric.get('description') or 'Imported metric; review its formula.'}\n\n"
                "## Caveats\n\n- Review formula, unit, filters, and date behavior before approval.\n"
            )
            prepared.append((metric_meta, metric_body, f"core/metrics/{metric_id}.md"))
    relationships = document.get("relationships", [])
    if not isinstance(relationships, list):
        raise SpaError("OSSIE relationships must be a list; nothing was staged")
    if relationships:
        warnings.append(
            f"{len(relationships)} relationship(s) were not staged; add them after the table drafts are approved"
        )

    evidence = (
        f"Imported from Apache OSSIE model {document.get('name', source.stem)}; "
        "requires human review"
    )
    staged = _stage_import_batch(
        [(meta, body, target, "new", evidence) for meta, body, target in prepared],
        root,
        "OSSIE import",
    )
    return {
        "staged_count": len(staged),
        "paths": staged,
        "warnings": sorted(set(warnings)),
    }


def import_ossie_relationship_drafts(
    input_path: str | Path, root: str | Path | None = None
) -> dict[str, Any]:
    """Stage OSSIE relationships as KGA table-join updates after tables are approved."""
    from spa.kg import review

    source = Path(input_path).expanduser()
    try:
        document = _unique_yaml_load(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, TypeError, yaml.YAMLError) as exc:
        raise SpaError(f"cannot read OSSIE model: {exc}") from exc
    if not isinstance(document, dict) or document.get("version") != OSSIE_VERSION:
        raise SpaError(f"OSSIE import supports version {OSSIE_VERSION!r} only")
    datasets = document.get("datasets")
    relationships = document.get("relationships")
    if not isinstance(datasets, list) or not datasets:
        raise SpaError("OSSIE model must contain a non-empty datasets list")
    if not isinstance(relationships, list) or not relationships:
        raise SpaError("OSSIE model must contain a non-empty relationships list")

    graph = load_graph(root)
    if graph.errors:
        raise SpaError("cannot import relationships into an invalid knowledge graph")

    datasets_by_id: dict[str, dict[str, Any]] = {}
    for dataset in datasets:
        if not isinstance(dataset, dict):
            raise SpaError("each OSSIE dataset must be a mapping; nothing was staged")
        dataset_id = _safe_id(dataset.get("name"), "dataset name")
        if dataset_id in datasets_by_id:
            raise SpaError(f"OSSIE dataset id {dataset_id!r} is repeated; nothing was staged")
        datasets_by_id[dataset_id] = dataset

    def approved_table(dataset_id: str) -> Node:
        dataset = datasets_by_id.get(dataset_id)
        if dataset is None:
            raise SpaError(f"relationship references unknown OSSIE dataset {dataset_id!r}")
        table = graph.get(dataset_id)
        if table is None or table.type != "table":
            raise SpaError(
                f"relationship table {dataset_id!r} must be approved in KGA first; nothing was staged"
            )
        if dataset.get("source") != table.get("full_name"):
            raise SpaError(
                f"OSSIE dataset {dataset_id!r} source does not match its approved KGA table"
            )
        return table

    def simple_fields(dataset_id: str) -> set[str]:
        dataset = datasets_by_id[dataset_id]
        fields = dataset.get("fields")
        if not isinstance(fields, list):
            raise SpaError(f"OSSIE dataset {dataset_id!r} needs a fields list; nothing was staged")
        names: set[str] = set()
        for field in fields:
            if not isinstance(field, dict):
                raise SpaError(f"OSSIE dataset {dataset_id!r} has a malformed field")
            name = field.get("name")
            expression = field.get("expression")
            sql = expression.get("sql") if isinstance(expression, dict) else None
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
                or sql != name
            ):
                raise SpaError(
                    f"OSSIE dataset {dataset_id!r} has a computed or invalid field; "
                    "nothing was staged"
                )
            if name.casefold() in {value.casefold() for value in names}:
                raise SpaError(f"OSSIE dataset {dataset_id!r} repeats field {name!r}")
            names.add(name)
        return names

    updates: dict[str, dict[str, Any]] = {}
    new_count = 0
    already_present_count = 0
    relationship_names: set[str] = set()
    relationship_keys: set[tuple[str, str, tuple[tuple[str, str], ...]]] = set()
    for relationship in relationships:
        if not isinstance(relationship, dict):
            raise SpaError("each OSSIE relationship must be a mapping; nothing was staged")
        relationship_id = relationship.get("name")
        if not isinstance(relationship_id, str) or not relationship_id.strip():
            raise SpaError("OSSIE relationship name must be a non-empty string")
        if len(relationship_id) > 200:
            raise SpaError("OSSIE relationship name is longer than 200 characters")
        if relationship_id.casefold() in relationship_names:
            raise SpaError(f"OSSIE relationship name {relationship_id!r} is repeated")
        relationship_names.add(relationship_id.casefold())

        from_id = _safe_id(relationship.get("from"), "relationship from")
        to_id = _safe_id(relationship.get("to"), "relationship to")
        if from_id == to_id:
            raise SpaError(f"relationship {relationship_id!r} cannot join a table to itself")
        from_table = approved_table(from_id)
        to_table = approved_table(to_id)
        from_fields = simple_fields(from_id)
        to_fields = simple_fields(to_id)
        from_columns = relationship.get("from_columns")
        to_columns = relationship.get("to_columns")
        if (
            not isinstance(from_columns, list)
            or not isinstance(to_columns, list)
            or not from_columns
            or len(from_columns) != len(to_columns)
        ):
            raise SpaError(
                f"relationship {relationship_id!r} needs non-empty, equally sized column lists"
            )

        normalized_pairs: list[tuple[str, str]] = []
        for from_column, to_column in zip(from_columns, to_columns, strict=True):
            if any(
                not isinstance(column, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", column)
                for column in (from_column, to_column)
            ):
                raise SpaError(
                    f"relationship {relationship_id!r} has an unsafe field name; nothing was staged"
                )
            from_table_columns = from_table.get("columns")
            to_table_columns = to_table.get("columns")
            if (
                from_column not in from_fields
                or to_column not in to_fields
                or not isinstance(from_table_columns, dict)
                or from_column not in from_table_columns
                or not isinstance(to_table_columns, dict)
                or to_column not in to_table_columns
            ):
                raise SpaError(
                    f"relationship {relationship_id!r} references an undeclared simple field"
                )
            normalized_pairs.append((from_column, to_column))
        if len({left.casefold() for left, _ in normalized_pairs}) != len(normalized_pairs) or len(
            {right.casefold() for _, right in normalized_pairs}
        ) != len(normalized_pairs):
            raise SpaError(f"relationship {relationship_id!r} repeats a join column")

        cardinality = relationship.get("cardinality")
        if cardinality is not None and (
            not isinstance(cardinality, str)
            or cardinality not in {"ManyToOne", "OneToMany", "OneToOne"}
        ):
            raise SpaError(f"relationship {relationship_id!r} has unsupported cardinality")
        signature = (from_id, to_id, tuple(normalized_pairs))
        if signature in relationship_keys:
            raise SpaError(f"relationship {relationship_id!r} duplicates an existing join")
        relationship_keys.add(signature)

        from_alias = from_table.get("alias")
        to_alias = to_table.get("alias")
        if any(
            not isinstance(alias, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias)
            for alias in (from_alias, to_alias)
        ):
            raise SpaError(
                f"relationship {relationship_id!r} needs safe aliases on both approved tables"
            )
        condition = " AND ".join(
            f"{from_alias}.{left} = {to_alias}.{right}" for left, right in normalized_pairs
        )
        existing_joins = updates.get(from_id, from_table.meta).get("joins") or []
        reverse_joins = updates.get(to_id, to_table.meta).get("joins") or []
        if not isinstance(existing_joins, list) or not isinstance(reverse_joins, list):
            raise SpaError(f"KGA table {from_id!r} has an invalid joins list")
        if _has_join_pairs(
            existing_joins, from_table, to_table, normalized_pairs
        ) or _has_join_pairs(
            reverse_joins,
            to_table,
            from_table,
            [(right, left) for left, right in normalized_pairs],
        ):
            already_present_count += 1
            continue
        table_meta = updates.setdefault(from_id, dict(from_table.meta))
        table_meta["joins"] = [*existing_joins, {"table": to_id, "condition": condition}]
        new_count += 1

    pending = {draft.id for draft in review.list_drafts(root)}
    conflict = sorted(pending & set(updates))
    if conflict:
        raise SpaError(
            "cannot stage relationship updates while table drafts are pending: "
            + ", ".join(conflict)
        )

    warnings = [
        "OSSIE relationship names and cardinality are not stored in KGA; KGA export infers cardinality from declared table grain and unique keys."
    ]
    prepared: list[tuple[dict[str, Any], str, str, str, str]] = []
    for table_id, meta in sorted(updates.items()):
        table = graph.require(table_id, "table")
        target = table.path.relative_to(graph.root).as_posix()
        prepared.append(
            (
                meta,
                table.body,
                target,
                "update",
                f"Imported equality joins from Apache OSSIE model "
                f"{document.get('name', source.stem)}; review before approval",
            )
        )
    staged = _stage_import_batch(prepared, root, "OSSIE relationship import")
    return {
        "staged_count": len(staged),
        "paths": staged,
        "relationship_count": len(relationships),
        "new_join_count": new_count,
        "already_present_count": already_present_count,
        "warnings": warnings if relationships else [],
    }
