# DataAgentBench discover rollup (ucbepic trend)

TraceBench imports **portable per-query validate outcomes** via `dab-discover-import` ([`DAB_DISCOVER.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/DAB_DISCOVER.md)). This repo does not run DAB datasets in CI; warehouse SQL agents can still emit discover-shaped audits from offline `validate.py` rollups.

## Build portable JSON

Map each query outcome into [`examples/dab/query-results-sketch.json`](../../examples/dab/query-results-sketch.json) (`dataset`, `query_id`, `success`, optional `pass_rate_runs`, `failure_reason`):

```bash
.venv/bin/python eval/build_dab_discover_summary.py \
  --run-id kga-dab-offline \
  --rows /tmp/dab-query-results.json \
  --out /tmp/dab-portable.json
tracebench dab-discover-import /tmp/dab-portable.json --json-out /tmp/dab-discover.json
```

Pair with Trajectory/context gates in [TraceBench context benchmark](https://github.com/Rajkumar-Ravichandran/TraceBench) when comparing data-agent tool loops to raw SQL accuracy.