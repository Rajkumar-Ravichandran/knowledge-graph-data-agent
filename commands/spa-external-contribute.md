---
description: Propose a local KG definition to an external knowledge base (advisory, confirmation required)
argument-hint: "<KG node id to propose upstream>"
---

Propose the local knowledge graph node `$ARGUMENTS` to the configured external knowledge
base using the `external-kb` skill.

1. Load the local node. If it does not exist, stop and say so; external contributions start
   from a live local node, not from chat text.
2. If no external adapter is configured, say "no external knowledge base configured" and stop.
3. `lookup` the term externally and show the comparison (same, compatible, conflicting).
4. Draft the external entry from the local node and run `spa scan` on it.
5. Show the draft and wait for explicit confirmation. Only then call `propose`.

The local knowledge graph stays the source of truth whatever the external reply is. Report the
draft, the comparison and either "not sent" or the external change request id.
