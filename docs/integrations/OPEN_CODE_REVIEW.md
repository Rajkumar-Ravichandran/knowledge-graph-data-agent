# Open Code Review with Knowledge Graph context

Open Code Review can use configured MCP tools during a commit review or a commit-range review.
This integration gives its reviewer read-only access to the Knowledge Graph Agent's documented
metric and table contracts. The review must still inspect the code change. Graph context does not
prove that the code is correct or that a metric changed.

This example uses the fictional Acme Support graph in this repository. MCP results become model
context. A local MCP server does not keep those results local when the review uses a remote model
provider. Do not expose a private business graph unless its data handling is approved.

## Build and verify a graph snapshot

Create the bundle from the Knowledge Graph Agent revision that you intend to use. Check for
pending graph edits first. The bundle records graph content; it does not contain the code-review
diff.

```sh
git status --short
./.venv/bin/spa kg pack --out /tmp/acme-support-review.spakg
./.venv/bin/spa kg verify /tmp/acme-support-review.spakg
```

Keep the bundle path fixed until the review is complete. Bundle mode serves a verified,
read-only snapshot and does not expose `kg_stage_draft`.

## Configure a narrow MCP tool list

Open Code Review stores MCP configuration in the user's global config. These commands add a
server named `spa_kg`; use a unique name if that name is already in use. Run them from this
repository so the Python path resolves to its project environment:

```sh
ocr config set mcp_servers.spa_kg.command "$(pwd)/.venv/bin/python"
ocr config set mcp_servers.spa_kg.args '["-m", "mcp_server", "--bundle", "/tmp/acme-support-review.spakg"]'
ocr config set mcp_servers.spa_kg.tools '["kg_search", "kg_get_node", "kg_get_metric_context", "kg_explain_path", "kg_bundle_info"]'
```

The allowlist contains only read tools. Bundle mode also omits `kg_stage_draft` and cannot use
Neo4j queries.

Run a commit review or a commit-range review from the project whose changes you want to check:

```sh
ocr review --commit HEAD
# Or, after fetching the base branch:
ocr review --from origin/main --to HEAD
```

Open Code Review does not make MCP tools available for an uncommitted workspace review. Its
MCP tools provide separate business context; they do not read the exact review snapshot. Build
the bundle from the intended graph revision and record the digest returned by `kg_bundle_info`
when you need to identify that context precisely.

When the review is complete, remove the global connection if you do not want it available to
later commit reviews:

```sh
ocr config unset mcp_servers.spa_kg
```

## Review guidance

Ask the reviewer to use `kg_search` to find the metric or table named by the change, then use
`kg_get_metric_context` for the documented formula, source table, filters, and known caveats.
Use `kg_explain_path` only when the graph declares a relevant path. Report a finding only when
the code evidence conflicts with a documented rule. If the graph has no matching rule, the rule
is stale, or the change uses dynamic SQL that the static lineage check cannot resolve, report
that the business-rule check is inconclusive. Do not infer a contract from a metric name.

Open Code Review still needs an enabled model provider or a delegated host agent. The MCP
server itself uses the local graph bundle and needs no API key.

See the [Open Code Review MCP documentation](https://github.com/alibaba/Open-Code-Review/blob/main/pages/src/content/docs/en/mcp.md)
and the [Knowledge Graph MCP server guide](../../mcp_server/README.md) for current tool and
configuration details.
