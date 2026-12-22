---
name: insights
description: Synthesise customer and operational insight across sources - warehouse metrics, VOC themes, survey comments, findings already in the KG, and any documents the user supplies - into ranked opportunities with evidence strength. Use for "what are the biggest pain points", "where should we invest", "pull together insights on billing contacts", "what do we know about cancellations", "prepare evidence for a proposal".
---

# insights

## When to use

The user wants a synthesis across several kinds of evidence, ending in prioritised
opportunities. If they want one metric or one root cause, use `metrics` or `rca` instead.

## Gates

1. **Validate scope first.** Before gathering anything, confirm the topic, the period and the
   sources with the user in one short message. Topic-free requests ("give me insights") get a
   clarifying question, not a full sweep.
2. **Every claim has a source.** Each insight lists its evidence items, each with a source
   type and a reference (query file, VOC record id, KG node id, document name).
3. **Evidence strength is explicit.** Rate each insight: strong (quantified in the warehouse
   and corroborated by VOC or a finding), moderate (one quantified source), weak (anecdotal or
   single-document). Never present weak evidence as strong.
4. **Numbers through the executor.** Any count or rate goes through `spa metric` or `spa sql`
   after `kg-resolver`.

## Steps

1. Confirm scope (gate 1).
2. Gather in parallel, one subagent per source when there are three or more (see
   `orchestration`):
   - metrics for the topic: `spa metric` by `topic`, `channel` or segment;
   - VOC themes: the `voc` skill (search and friction modes);
   - prior conclusions: `knowledge_graph/log/findings/`;
   - documents the user attached.
3. Summarise what each source returned, including sources that returned nothing.
4. Synthesise insights: one statement each, with evidence and strength.
5. Rank opportunities by reach (contacts or customers affected), impact (metric movement
   expected), confidence (evidence strength) and effort (if the user provides it). Show the
   scores, not only the order.
6. Save to `$SPA_HOME/output/` and run `spa judge`.
7. Offer to stage any new, durable finding with `contribute`.

## Output

`## Answer` (top three opportunities in a sentence each), `## Evidence` (insight table:
statement, sources, strength), a ranked opportunity table with the scoring inputs,
`## Method`, `## Caveats` (gaps in coverage, weak evidence), `## SIGNALS`.
