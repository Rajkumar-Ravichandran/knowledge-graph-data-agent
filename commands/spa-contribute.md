---
description: Stage new or corrected knowledge as a KG draft for human review
argument-hint: "<what the knowledge graph should learn, e.g. 'BPO also means partner_c'>"
---

Capture `$ARGUMENTS` as a staged knowledge graph draft using the `contribute` skill.

1. Identify the node type (lexicon, metric, table, segment, sql-pattern, data-incident,
   finding) and whether this is a new node, an update or a deprecation.
2. Start from `knowledge_graph/_templates/` and follow `knowledge_graph/SCHEMA.md`.
3. Write the complete draft to `knowledge_graph/_staged/` with its `staging:` block. Never edit
   live nodes.
4. Check it:

   ```bash
   spa kg validate
   spa kg review list
   ```

5. Run `spa scan` on the draft and remove anything it flags.

If `$ARGUMENTS` is empty, ask what should be added or corrected and where the knowledge comes
from. Report the draft path, the validation result and the command a reviewer runs to promote
it (`spa kg review`).
