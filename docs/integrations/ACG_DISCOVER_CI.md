# Agent Context Graph discover (TraceBench)

Portable summaries from [agent-context-graph](https://github.com/Rajkumar-Ravichandran/agent-context-graph):

```bash
pip install -e /path/to/agent-context-graph
acg export-discover --db /tmp/acg.db --out /tmp/acg-summary.json
tracebench acg-discover-import /tmp/acg-summary.json --json-out /tmp/acg-audit.json
```

Row builder (KGA): `python eval/build_acg_discover_summary.py --out /tmp/acg-summary.json` (set `ACG_REPO` to an [agent-context-graph](https://github.com/Rajkumar-Ravichandran/agent-context-graph) checkout, or `pip install` ACG). Portfolio: add `--portfolio`.

Or stdout from the ACG repo: `python eval/build_portfolio_discover_summary.py`.

TraceBench: [`integrations/ACG.md`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/ACG.md) · sketch [`examples/acg/summary-sketch.json`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/examples/acg/summary-sketch.json). Portfolio smoke: **19** importers.