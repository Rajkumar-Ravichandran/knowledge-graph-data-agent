# Knowledge Graph Data Agent for Codex

This is an installable Codex plugin built from the repository's shared skills and local
runtime. It uses a typed knowledge graph to define metrics, tables, filters, and joins.

## Install

Add this GitHub repository as a Codex plugin marketplace. Then install
`knowledge-graph-data-agent` from that marketplace. The repository marketplace entry is
`.agents/plugins/marketplace.json`.

## Local use and limits

- The plugin exposes skills. It does not start an MCP server or connect to a cloud API.
- The bundle includes a synthetic Acme Support knowledge graph for offline practice.
- No API key is needed for the bundled example. Some optional skills can use external
  services only when you configure and invoke them.
- The plugin does not include a production database, credentials, or customer data.
- Review each skill before use. Skills can run local commands when the user requests them.
- The first CLI use may install the declared Python runtime dependencies.

The package is generated from `skills/`, `agents/`, `knowledge_graph/`, `src/spa/`, and
the approved runtime scripts. Do not edit this directory by hand. Run
`python scripts/build_codex_plugin.py` to rebuild it or pass `--check` to verify it.

`MANIFEST.json` lists each packaged file, its SHA-256 digest, and its source.
