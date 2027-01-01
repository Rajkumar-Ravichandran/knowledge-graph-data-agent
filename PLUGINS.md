# Companion plugins

The data agent works on its own. These are kinds of companion plugins that make it more
useful in day-to-day work. None is required, none is pinned, and nothing here is endorsed:
pick whichever implementation your organisation already trusts.

## Install the agent itself

The repository root is a plugin marketplace (`.claude-plugin/marketplace.json`) that lists
one plugin, built into `plugin/` by `scripts/build_plugin.py`:

```
/plugin marketplace add <path-or-git-url-of-this-repository>
/plugin install service-performance-data-agent@service-performance-data-agent
```

Inside a clone of this repository you do not need the plugin: the agent reads `AGENTS.md`,
`skills/` and `knowledge_graph/` directly.

## Install the Codex plugin

The repository also has a Codex marketplace entry in `.agents/plugins/marketplace.json`.
Add this GitHub repository as a Codex plugin marketplace, then install
`knowledge-graph-data-agent`. The generated package is in
`plugins/knowledge-graph-data-agent/` and is built from the shared skills and local runtime.
Run `python scripts/build_codex_plugin.py` to build the package, or add
`python scripts/build_codex_plugin.py --check` to a local review before you publish changes.

The plugin includes the synthetic Acme Support knowledge graph and starts its MCP server
locally in read-only mode. It does not connect to a cloud API. The server exposes graph
search, metric context, node, relationship, and graph-stat tools. It hides draft-writing
tools and does not include customer data, credentials, or a production database. First MCP
startup installs the optional MCP SDK into the plugin's managed Python environment. The
plugin requires a local executor; hosted threads do not run its MCP server.

## Recommended companions

| Kind | What it adds | Used by |
|---|---|---|
| Warehouse client or MCP server | Schema browsing and catalogue search for your real warehouse | `warehouse`, `new-domain` |
| Data catalogue / lineage | Finding upstream tables and owners before drafting table nodes | `github-crawler`, `new-domain` |
| Source control CLI integration | Reading PRs and posting review comments | `pr-review`, `pr-review-invoke` |
| Chat workspace integration | Posting approved summaries to a channel | `slack` |
| Documents and slides integration | Filling review templates after confirmation | `business-review` |
| Knowledge base / wiki adapter | Advisory lookups against a shared metric catalogue | `external-kb` |
| Notebook or plotting tooling | Richer charts and exploratory work | `viz`, `stats` |
| Output-compression or brevity mode | Shorter chat replies for experienced users | any |

## Choosing a companion

- **Least privilege.** Give warehouse companions a read-only role. The agent's executor
  blocks mutating SQL, but a companion's own tools are outside its guard.
- **Credentials stay outside the repository.** Configure companions through your agent
  client's settings or environment variables; `.mcp.json.example` shows the shape with
  placeholders only.
- **Pin versions** in your own marketplace or settings once you have tested a companion.
- **Local knowledge wins.** If a companion offers its own metric definitions, treat them as
  advisory (see the `external-kb` skill); the local knowledge graph is the source of truth.

## Keeping this file honest

`.claude-plugin/marketplace.json` is the source of truth for what the marketplace installs.
If you add a companion to the marketplace, add a row here with the skills that use it.
