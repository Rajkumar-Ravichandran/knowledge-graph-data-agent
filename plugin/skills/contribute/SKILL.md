---
name: contribute
description: Capture new or corrected domain knowledge as a staged knowledge graph draft for human review - a new lexicon term, a missing caveat, a wrong filter, a data incident, a reusable SQL pattern, a finding worth keeping. Use for "add this to the KG", "remember that X means Y", "this definition is wrong", "log this data issue", or whenever an analysis uncovers something the KG should know.
---

# contribute

The agent proposes; a person approves. Writing a draft to `knowledge_graph/_staged/` is the
only knowledge graph write the agent makes on its own.

## When to use

- The user corrects a definition, filter or term.
- An analysis hits an undocumented quirk (unexpected literal, gap in the data, a join that
  fans out).
- A finding is worth keeping for future questions.
- A Tier 4 run produced a new **Evidence Log** row for `causal-dag` (append-only section).

## Steps

1. **Finish or pause the analysis first.** Never edit live nodes under `core/`,
   `methodology/`, `context/` or `log/` mid-analysis.
2. **Start from the template** for the node type in `knowledge_graph/_templates/<type>.md`.
   Field rules are in `knowledge_graph/SCHEMA.md`.
3. **Write the complete proposed node** (for an update, the whole node, not a patch) with a
   `staging:` block in its frontmatter:

   ```yaml
   staging:
     change_type: new          # new | update | deprecate
     target_node: core/lexicon/escalation.md   # where it should live, relative to knowledge_graph/
     evidence: Seen in 2025-10 contacts; users say "escalation" for transferred contacts.
     proposed: 2026-11-24
   ```

   Save it as `knowledge_graph/_staged/<folder>/<id>.md`, where `<folder>` is the target's
   directory name (for example `lexicon`). From Python, `spa.kg.review.stage(meta, body,
   target_node, change_type, evidence)` writes the same thing.
4. **Check it** with `spa kg review`, which lists staged drafts and validates each against
   its target type. Fix any reported problems.
5. **Hand off.** Tell the user the draft path and what it changes. A person decides:

   ```bash
   spa kg review                          # list drafts and their validation results
   spa kg review --diff <id>              # compare a draft with the live node
   spa kg review --approve <id>           # validate, write the node, remove the draft
   spa kg review --reject <id> --note "..."   # move to _staged/_rejected/
   ```

## Do

- Keep one concept per draft.
- Put evidence in the `staging.evidence` line and the body (the query, the dates, the
  observed values).
- Link related nodes in `related:` so the resolver can find the new node.

## Causal DAG evidence log

For `methodology/analytical/causal-dag.md` only: you may stage a draft that **appends** rows
below the Evidence Log anchor (`<!-- evidence-log-anchor -->`). Never delete or rewrite prior
log rows. Promoting an edge from `candidate` to `supported` is a **structural** change — stage
a full node update, not a log-only edit.

## Don't

- Don't approve your own drafts unless the user explicitly asks you to.
- Don't put real customer data, credentials or personal names in a node.
- Don't change a node that the current `kg_resolution.md` depends on during the analysis.

## Output

The staged path, the node type and id, the change type, the validation result and a
one-line summary of the change.
