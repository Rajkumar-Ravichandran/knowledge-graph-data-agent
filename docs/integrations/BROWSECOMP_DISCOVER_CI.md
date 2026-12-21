# BrowseComp-Plus discover (CI-friendly)

[KGA](../../) complements warehouse SQL agents with **fixed-corpus deep-research** eval maps. TraceBench imports offline summaries via [`browsecomp-discover-import`](https://github.com/Rajkumar-Ravichandran/TraceBench/blob/main/integrations/BROWSECOMP_DISCOVER.md) — no Hugging Face corpus or LLM judge in CI.

## Build portable summary

```bash
python eval/build_browsecomp_discover_summary.py \
  --run-id kga-browsecomp-sketch \
  --rows examples/browsecomp/query-results-sketch.json \
  --out /tmp/browsecomp-portable.json
```

Import (TraceBench checkout):

```bash
tracebench browsecomp-discover-import /tmp/browsecomp-portable.json --json-out /tmp/discover.json
```

Row fields mirror post-`evaluate_run.py` aggregation from [texttron/BrowseComp-Plus](https://github.com/texttron/BrowseComp-Plus). Keep `retriever_label` stable when comparing agent stacks; pair with [`export_tracebench_context.py`](../../eval/export_tracebench_context.py) for warehouse tool-output gates on SQL paths.