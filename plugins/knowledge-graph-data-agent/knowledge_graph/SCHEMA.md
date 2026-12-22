# Knowledge graph schema

Every node is one markdown file: YAML frontmatter, then a body. `spa kg validate` enforces
this schema locally, using the taxonomy in `src/spa/kg/taxonomy.py`. Run `make check` before
opening a pull request. When this page and the code disagree, the code wins; fix the page.

## How a node's type is determined

The type comes from the first directory in the node's path that is a typed directory.
`core/metrics/fcr_rate.md` is a `metric`. The facet roots (`core/`, `methodology/`,
`context/`, `log/`, `domains/`) only group directories; they never carry a type. So
`domains/billing/metrics/refund_rate.md` is also a `metric`.

Files and directories starting with `_` are skipped (`_templates/`, `_staged/`).

| Directory | Type | Facet |
|---|---|---|
| `metrics/` | `metric` | core |
| `tables/` | `table` | core |
| `segments/` | `segment` | core |
| `dimensions/` | `dimension` | core |
| `sql-patterns/` | `sql-pattern` | core |
| `lexicon/` | `lexicon` | core |
| `analysis-patterns/` | `analysis-pattern` | methodology |
| `analytical/` | `analytical` | methodology |
| `business-context/` | `business-context` | context |
| `data-incidents/` | `data-incident` | log |
| `findings/` | `finding` | log |
| `entities/` | `entity` | core |
| `vendors/` | `vendor` | context |
| `dimension-values/` | `dimension-value` | core (one node per value; never a group-by) |
| `reference/` | `reference` | reference |

`TARGETS.md` and `SOURCES.md` at the root are documents, not nodes.

## Universal fields (every node)

| Field | Rule |
|---|---|
| `id` | Lowercase letters, digits, `_` and `-`. Equals the filename stem, except findings and data incidents, which may add a date prefix to the filename. Globally unique. |
| `title` | Human-readable. |
| `type` | Must match the type from the path. |
| `last_verified` | `YYYY-MM-DD`. Older than 180 days is reported, and fails `spa kg validate --fail-stale`. |
| `related` | List of bare node ids. Every id must exist. May be `[]`. |

## Per-type fields

| Type | Required | Optional |
|---|---|---|
| `metric` | `table`, `numerator`, `unit`, `direction`, `valid_range`, `date_column` | `denominator`, `volume`, `aliases`, `typical_range`, `typical_grain`, `min_volume` |
| `table` | `full_name`, `alias`, `grain`, `date_column`, `columns` | `mandatory_filters` (each `column`, `sql`, optional `reason`), `known_literals`, `joins`, `refresh`, `freshness_column` (column the freshness probe reads instead of `date_column`; `none` for dimensions whose dates stop moving) |
| `segment` | `table`, `filter` | `aliases` |
| `dimension` | `table`, `column` | `values` |
| `sql-pattern` | `queries_tables`, `computes_metrics` | |
| `lexicon` | `term`, `means` | `aliases` |
| `analysis-pattern` | `analyzes` | |
| `data-incident` | `affects_metrics`, `start`, `end`, `status` | |
| `finding` | `finding_type`, `date`, `status`, `metrics` | `segments`, `direction` |
| `entity` | `primary_table`, `key` | |
| `vendor` | `vendor_literal` | |
| `dimension-value` | `group`, `available` (`true`/`false`) | |
| `reference` | `reference_kind` (`taxonomy`, `friction-point`) | |

Enumerations:

- `metric.direction`: `higher_better`, `lower_better`, `neutral`
- `metric.unit`: `count`, `rate`, `minutes`, `score`, `dollars`
- `data-incident.status`: `open`, `resolved`, `monitoring`
- `finding.status`: `active`, `superseded`, `stale`
- `finding.finding_type`: `rca`, `trend`, `anomaly`, `experiment`, `data-quality`

## Cross-reference checks

- Every id in `related`, `queries_tables`, `computes_metrics`, `analyzes`,
  `affects_metrics`, `metrics` and `segments` must exist.
- A metric's `table` and a segment's or dimension's `table` must be `table` nodes.
- A table's `joins[].table` must be `table` nodes, and each join needs a `condition`.
  (The key is `condition`, not `on`: YAML 1.1 parses a bare `on` key as the boolean `true`.)
- Every `sql` block in a `sql-pattern` must pass the read-only SQL guard and the query
  contract (mandatory filters present).

## Source provenance audit

Nodes record source IDs in a `## Source` section. `spa kg provenance` reports citation coverage
by node type and flags IDs that do not exist in `SOURCES.md`. Use `--details` to list nodes
without a registered citation. Use `--fail-missing` when a workflow requires every live node to
cite at least one registered source. This audit does not add citations or alter graph files.

Before a registered source changes, run `spa kg source-impact <source-id>` to list every live
node that cites it, with its `last_verified` date. The command does not change nodes; review and
update each affected node through the normal staged curation process.

Nodes that state facts about the generated warehouse, metric values, operational policies,
incidents, or historical findings must cite the source that supports those facts. Use
`src-generator` for generated schemas and literals, `src-profiling` for measured rates, shares
and counts, and the relevant organisational source for fictional operating context. Locally
authored analysis methods and reference taxonomies can remain uncited when no registered source
supports them.

## Body headings

Missing canonical headings are warnings (errors under `--strict`). The list lives in
`TYPE_HEADINGS` in `src/spa/kg/taxonomy.py`:

- `metric`: `## Definition`, `## Caveats`
- `table`: `## Purpose`, `## Caveats`
- `sql-pattern`: `## SQL`
- `finding`: `## Summary`, `## Evidence`
- `data-incident`: `## Impact`, `## Workaround`
- `entity`: `## Definition`, `## Identifiers`
- `vendor`: `## Profile`, `## Key quirks`
- `dimension-value`: `## Profile`
- `reference`: `## Purpose`

## How the agent uses it

- **Metric registry.** Metric, table and segment nodes *are* the registry. There is no
  second copy in code, so they cannot drift apart.
- **Query contract.** A table's `mandatory_filters` and `known_literals` are enforced on
  every query the agent runs.
- **Resolver.** Metric `aliases`, segment `aliases` and lexicon nodes map the user's words
  to node ids.
