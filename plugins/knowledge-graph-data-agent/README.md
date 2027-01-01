# Knowledge Graph Data Agent for Codex

This is an installable Codex plugin built from the repository's shared skills and local
runtime. It uses a typed knowledge graph to define metrics, tables, filters, and joins.

## Install

Add this GitHub repository as a Codex plugin marketplace. Then install
`knowledge-graph-data-agent` from that marketplace. The repository marketplace entry is
`.agents/plugins/marketplace.json`.

## Local use and limits

- The plugin starts a local, read-only MCP server over its bundled synthetic knowledge graph.
- The server hides draft-writing tools. It does not connect to a cloud API.
- The plugin requires a local executor. Hosted threads do not run its local MCP server.
- The bundle includes a synthetic Acme Support knowledge graph for offline practice.
- No API key is needed for the bundled example. Some optional skills can use external
  services only when you configure and invoke them.
- The plugin does not include a production database, credentials, or customer data.
- Review each skill before use. Skills can run local commands when the user requests them.
- The first CLI use may install the declared Python runtime dependencies.
- First MCP startup also installs the optional `mcp` dependency into the managed local Python environment.

The package is generated from `skills/`, `agents/`, `knowledge_graph/`, `src/spa/`, and
the approved runtime scripts. Do not edit this directory by hand. Run
`python scripts/build_codex_plugin.py` to rebuild it or pass `--check` to verify it.

`MANIFEST.json` lists each packaged file, its SHA-256 digest, and its source.
