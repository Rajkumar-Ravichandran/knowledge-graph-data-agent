# MCPMark discover (CI-friendly)

Warehouse analytics agents often use **Postgres / filesystem MCP** tools alongside guarded SQL. TraceBench imports offline MCPMark rollups via [`mcpmark-discover-import`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/MCPMARK.md) — no MCP sandboxes in KGA CI.

## Build portable summary

```bash
python eval/build_mcpmark_discover_summary.py \
  --run-id kga-mcpmark-sketch \
  --rows examples/mcpmark/task-results-sketch.json \
  --out /tmp/mcpmark-portable.json
```

Set `mcpmark_verified: true` in row input when using the **MCPMark Verified** task set (Dec 2025); TraceBench fails discover on `false` with a non-comparable finding ([#135](https://github.com/Rajkumar-Ravichandran/TraceBench/pull/135)).

```bash
tracebench mcpmark-discover-import /tmp/mcpmark-portable.json --json-out /tmp/mcpmark-discover.json
```

Pair postgres MCP failures with [`export_tracebench_context.py`](../../eval/export_tracebench_context.py) tool-output gates on passing SQL paths.