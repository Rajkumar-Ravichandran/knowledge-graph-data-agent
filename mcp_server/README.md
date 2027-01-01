# Knowledge graph MCP server

An [MCP](https://modelcontextprotocol.io) server that lets an agent query the knowledge graph
(KG) with tools instead of reading many markdown files. The most useful tool,
`kg_get_metric_context`, returns a metric's formula, source table, mandatory filters, known
literals, joinable segments and dimensions, SQL patterns, open data incidents, active findings
and caveats in one response.

Two backends serve the same tools:

| Backend | Needs | When to use |
|---|---|---|
| `markdown` (default) | nothing beyond this repo | Always works. Reads `knowledge_graph/` and reloads when a file changes. |
| `neo4j` (optional) | Neo4j 5.x, `pip install neo4j`, `NEO4J_*` settings | Large graphs, ad hoc Cypher (`kg_cypher`). |

Markdown is the system of record. The Neo4j graph is a disposable cache rebuilt from it.

## Run

```bash
pip install mcp                               # the MCP Python SDK (1.x or 2.x)
python -m mcp_server                          # markdown backend, stdio transport
python -m mcp_server --read-only              # hide and reject staged-draft writes
python -m mcp_server --list-tools             # print tool specs (no SDK needed)
```

`--read-only` removes `kg_stage_draft` from tool discovery and rejects direct calls to it. The
Codex plugin always starts the bundled synthetic graph with this flag.

Register it with your MCP client. `.mcp.json.example` at the repo root has a ready entry:

```json
{
  "mcpServers": {
    "spa-kg": {
      "command": ".venv/bin/python",
      "args": ["-m", "mcp_server"],
      "env": {"SPA_KG_ROOT": "knowledge_graph"}
    }
  }
}
```

### Serve a portable graph snapshot

Pack and verify a graph before you share it:

```bash
spa kg pack --out ./knowledge.spakg
spa kg verify ./knowledge.spakg
python -m mcp_server --bundle ./knowledge.spakg
```

Bundle mode checks the complete archive and graph before it starts. It serves a private
temporary copy as a fixed read-only snapshot. It does not watch the source file or allow
`kg_stage_draft`. The `kg_bundle_info` tool returns the content digest and node counts for
the snapshot used by this session. The digest checks integrity. It does not prove who made
the bundle. Stop and restart the MCP process to serve a different bundle.

The server validates every tool call against its advertised input schema before dispatch. It
checks required fields, types, enum values, numeric bounds and unexpected top-level fields.
Invalid calls return an error and do not reach the graph store or draft writer.

## Tools

| Tool | What it returns |
|---|---|
| `kg_search` | Ranked nodes for a query (id, title, aliases, body), optionally one type |
| `kg_get_node` | Frontmatter, body (excerpt unless `full`), outgoing and incoming edges |
| `kg_get_metric_context` | Formula + table + filters + literals + segments + dimensions + patterns + incidents + findings + quirks, plus a SQL template |
| `kg_neighbors` | Connected nodes up to depth 3, optionally one relationship |
| `kg_explain_path` | One deterministic shortest declared path, with each relation, direction, source file and frontmatter field. `max_depth` is bounded from 1 to 8. A declared path does not prove runtime warehouse lineage; no path means none was found within the selected depth. |
| `kg_list_by_type` | All nodes of a type |
| `kg_stats` | Node counts by type, edge counts by relationship |
| `kg_stage_draft` | Writes a proposal to `knowledge_graph/_staged/`; never edits live nodes |
| `kg_bundle_info` | Verified digest and counts for a bundle-backed read-only session |
| `kg_cypher` | Neo4j backend only. Read-only Cypher; write clauses are rejected |

Names and aliases both work as ids: `kg_get_metric_context {"metric": "fcr"}` resolves the
`fcr` alias to `fcr_rate`.

For a smaller response, pass both the natural-language question and a character limit:

```json
{"metric": "fcr", "query": "chat contacts by vendor", "max_chars": 6000}
```

The server keeps the complete metric definition, source table contract, mandatory filters, SQL
template, incidents and caveats. It ranks optional segments, dimensions, patterns, findings and
related nodes against the query, then includes whole nodes until the rendered JSON reaches the
limit. Omitted nodes remain listed by exact ID under `deferred`; retrieve their full contents with
`kg_get_node`. If the required context and deferred-node references cannot fit, the tool returns
an error with the minimum safe size and no partial context. The limit counts rendered JSON
characters, not model tokens. Omitting `max_chars` keeps the full response behavior.

The SQL template is included only when the selected date column is declared by the source table.
`spa kg validate` rejects missing columns and mismatched table aliases before they can be approved.

On the included graph, the FCR context is 5,138 rendered characters. A 3,500-character pack
for “chat contacts by vendor” uses 3,428 characters and retains the vendor dimension, a
vendor/channel SQL pattern and the active chat finding. Other nodes remain listed under
`deferred`. This measures payload size only. It does not measure model answer quality or token use.

### Edges

Edges come from frontmatter (see `typed_edges` in `kgstore.py`). The same function feeds the
Neo4j migration and `graph/build_graph.py`.

| Frontmatter | Relationship |
|---|---|
| `related` | `RELATED_TO` |
| metric `table` | `USES_TABLE` |
| segment / dimension `table` | `ON_TABLE` |
| table `joins[].table` | `JOINS` (with `condition`) |
| `queries_tables` / `computes_metrics` | `QUERIES` / `COMPUTES` |
| `analyzes` / `affects_metrics` | `ANALYZES` / `AFFECTS` |
| finding `metrics` / `segments` | `ABOUT_METRIC` / `ABOUT_SEGMENT` |

### Writes go through review

`kg_stage_draft` writes `_staged/<dir>/<id>.md` with a `staging:` block (`change_type`,
`target_node`, `evidence`, `proposed`). A person then runs `spa kg review` to approve or
reject it. The tool refuses to stage a `new` node whose id already exists, an `update` for a
node that does not exist, a target outside the KG, or a second draft for the same id (a
person approves or rejects the first one before another can be staged). Table and metric
drafts must use plain identifiers for `full_name`, `alias`, `date_column` and column names,
and each `mandatory_filters.sql` must be a single predicate that passes the SQL guard.

## Optional Neo4j backend

```bash
pip install neo4j
cp .env.example .env                          # fill in NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
python mcp_server/migrate_kg.py --dry-run     # plan only: counts and dangling references
python mcp_server/migrate_kg.py --clean       # load the graph
python mcp_server/validate_migration.py       # counts per type/relationship must match
mcp_server/doctor.sh                          # diagnose driver, settings, port, auth, freshness
python -m mcp_server --backend neo4j
```

### Read-only `kg_cypher`

`kg_cypher` rejects results over 500 rows; refine larger queries with `LIMIT` so partial
results cannot be mistaken for complete results. It is refused unless three checks agree: a
static pass
(no write or admin clause, no `IN TRANSACTIONS`, no procedure outside a short `db.labels`-style
allowlist, nothing from `apoc.*`, `dbms.*` or `gds.*`, after removing comments, strings and
backticks), Neo4j's own `EXPLAIN` plan reporting query type `r`, and a read transaction
(`execute_read`). None of these replaces database permissions. Run the server as a user that
holds only the built-in `reader` role, and keep the migration user (which needs writes) separate:

```cypher
CREATE USER kg_reader SET PASSWORD 'change-me' CHANGE NOT REQUIRED;
GRANT ROLE reader TO kg_reader;
```

`scripts/sync_kg.sh` rebuilds the graph only when markdown is newer than the last migration;
it fails open, so it is safe in a session-start hook. `docs/neo4j-cookbook.md` has example
Cypher queries. GitHub Actions are disabled for this repository. Run the migration locally
with `scripts/sync_kg.sh` and configure the database in your local environment.
