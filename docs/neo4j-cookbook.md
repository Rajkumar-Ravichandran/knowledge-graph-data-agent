# Neo4j cookbook

Example Cypher for the optional Neo4j copy of the knowledge graph. Load it first with
`python mcp_server/migrate_kg.py --clean` (see `mcp_server/README.md`). Run these in the
Neo4j browser, with `cypher-shell`, or through the MCP server's read-only `kg_cypher` tool.

The markdown files stay the source of truth. Never edit the graph by hand: change the
markdown (through a staged draft) and re-migrate.

## Graph model

```text
(:KGNode {id, type, title, path, body, meta_json})     one per markdown node
    + a label per type: :Metric, :Table, :Segment, :Dimension, :SqlPattern, :Lexicon,
      :AnalysisPattern, :Analytical, :BusinessContext, :DataIncident, :Finding, ...

(metric)-[:USES_TABLE]->(table)          metric `table`
(segment|dimension)-[:ON_TABLE]->(table) `table`
(table)-[:JOINS {condition}]->(table)    table `joins`
(pattern)-[:QUERIES]->(table)            sql-pattern `queries_tables`
(pattern)-[:COMPUTES]->(metric)          sql-pattern `computes_metrics`
(method)-[:ANALYZES]->(node)             analysis-pattern `analyzes`
(incident)-[:AFFECTS]->(metric)          data-incident `affects_metrics`
(finding)-[:ABOUT_METRIC]->(metric)      finding `metrics`
(finding)-[:ABOUT_SEGMENT]->(segment)    finding `segments`
(a)-[:RELATED_TO]->(b)                   `related`

(:KgMeta {id: 'kg-meta', migrated_at, node_count, edge_count, schema_version})
```

Type-specific fields (formulas, filters, literals) live in `meta_json`. Parse it in your
client, or use `apoc.convert.fromJsonMap` if the APOC plugin is installed.

## Health

```cypher
// When was the graph built, and how big is it?
MATCH (m:KgMeta {id: 'kg-meta'}) RETURN m.migrated_at, m.node_count, m.edge_count;

// Nodes per type
MATCH (n:KGNode) RETURN n.type AS type, count(*) AS nodes ORDER BY nodes DESC;

// Edges per relationship
MATCH (:KGNode)-[r]->(:KGNode) RETURN type(r) AS rel, count(*) AS edges ORDER BY edges DESC;

// Isolated nodes (no links in or out): candidates for better `related` lists
MATCH (n:KGNode) WHERE NOT (n)--() RETURN n.type, n.id ORDER BY n.type, n.id;
```

## Metrics

```cypher
// Everything one hop from a metric
MATCH (m:Metric {id: 'fcr_rate'})-[r]-(x:KGNode)
RETURN type(r) AS rel, x.type AS type, x.id AS id ORDER BY rel, id;

// Each metric with its source table
MATCH (m:Metric)-[:USES_TABLE]->(t:Table) RETURN m.id AS metric, t.id AS table ORDER BY metric;

// Segments usable with a metric: on its table or on a table it joins to
MATCH (m:Metric {id: 'fcr_rate'})-[:USES_TABLE]->(t:Table)
OPTIONAL MATCH (t)-[:JOINS]-(j:Table)
WITH m, collect(DISTINCT t) + collect(DISTINCT j) AS tables
UNWIND tables AS tbl
MATCH (s:Segment)-[:ON_TABLE]->(tbl)
RETURN DISTINCT s.id AS segment, tbl.id AS via_table;

// Metrics with no SQL pattern that computes them (documentation gap)
MATCH (m:Metric) WHERE NOT (:SqlPattern)-[:COMPUTES]->(m) RETURN m.id;

// Open data incidents and the metrics they affect
MATCH (i:DataIncident)-[:AFFECTS]->(m:Metric)
WHERE i.meta_json CONTAINS '"status": "open"' OR i.meta_json CONTAINS '"status": "monitoring"'
RETURN i.id, i.title, collect(m.id) AS metrics;
```

## Tables and joins

```cypher
// Join graph with conditions
MATCH (a:Table)-[j:JOINS]->(b:Table) RETURN a.id, b.id, j.condition ORDER BY a.id;

// Shortest join path between two tables
MATCH p = shortestPath((a:Table {id: 'surveys'})-[:JOINS*..4]-(b:Table {id: 'agents'}))
RETURN [n IN nodes(p) | n.id] AS path, [r IN relationships(p) | r.condition] AS conditions;

// Tables no metric uses
MATCH (t:Table) WHERE NOT (:Metric)-[:USES_TABLE]->(t) RETURN t.id;
```

## Findings and methodology

```cypher
// Findings per metric, newest first (date is inside meta_json)
MATCH (f:Finding)-[:ABOUT_METRIC]->(m:Metric)
RETURN m.id AS metric, f.id AS finding, f.title ORDER BY metric, finding DESC;

// Which analysis patterns apply to a metric, directly or through its table
MATCH (a:AnalysisPattern)-[:ANALYZES]->(x)
WHERE x.id = 'aht_minutes' OR (x:Table AND (:Metric {id: 'aht_minutes'})-[:USES_TABLE]->(x))
RETURN DISTINCT a.id, a.title;
```

## Search

```cypher
// Case-insensitive text search over titles and bodies
MATCH (n:KGNode)
WHERE toLower(n.title) CONTAINS 'transfer' OR toLower(n.body) CONTAINS 'transfer'
RETURN n.type, n.id, n.title LIMIT 25;

// Optional: a full-text index for larger graphs (run once, outside kg_cypher)
// CREATE FULLTEXT INDEX kg_text IF NOT EXISTS FOR (n:KGNode) ON EACH [n.title, n.body];
// CALL db.index.fulltext.queryNodes('kg_text', 'handle time') YIELD node, score
// RETURN node.id, score LIMIT 10;
```

## Neighbourhoods

```cypher
// Two-hop neighbourhood of a node, as paths (good for the browser's graph view)
MATCH p = (n:KGNode {id: 'contacts'})-[*1..2]-(:KGNode) RETURN p LIMIT 200;

// Most connected nodes
MATCH (n:KGNode) RETURN n.id, n.type, COUNT { (n)--() } AS degree ORDER BY degree DESC LIMIT 15;
```
