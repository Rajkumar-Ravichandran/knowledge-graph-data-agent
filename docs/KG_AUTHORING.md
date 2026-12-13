# Authoring knowledge graph nodes

A node is worth writing when it stops someone (or an agent) from getting a number wrong.
Budget about half an hour for a first node; most of it is finding out what is true.

This page is about judgement: what makes a node useful. For a validated example of every
node type, see [ONBOARDING.md](ONBOARDING.md#5-authoring-each-node-type); for the field rules,
`knowledge_graph/SCHEMA.md`; for conventions on ids and wording, [STYLE_GUIDE.md](../STYLE_GUIDE.md).

## The loop

1. Copy the `_template.md` from the folder the node belongs in (or the matching file in
   `knowledge_graph/_templates/`) and rename it to `<id>.md`. The folder decides the type
   (see `knowledge_graph/SCHEMA.md`).
2. Fill in the frontmatter. `id` equals the filename (findings and incidents may add a date
   prefix to the filename). `related` lists bare ids, not paths or links.
3. Write the body under the canonical headings for the type.
4. Validate: `spa kg validate --files <your file>`, then `spa kg validate --strict`.
   (`--strict` turns warnings into errors; staleness is reported but only fails with
   `--fail-stale`.)
5. Regenerate the index: `spa kg index`.
6. Check it does what you meant: `spa kg resolve "<a real question>"`, and for metrics
   `spa metric <id> --start ... --end ... --show-sql`.
7. Run `spa kg validate --strict` locally before you open a pull request. GitHub Actions are
   disabled for this repository.

Agents follow the same rules but stage drafts instead (`spa kg review`), so a person always
approves what enters the graph. A pending draft ID can only be staged once; edit that draft
in place or reject it before proposing the same ID again. Staging refuses duplicate IDs
across KG directories rather than replacing an existing proposal.

## What good looks like

**State the grain.** "One row per contact" prevents the fan-out bug where a join to a
one-to-many table silently multiplies a count.

**Make filters mandatory, not advisory.** If forgetting a filter gives a wrong number, put it
in `mandatory_filters`. The contract will then reject any query that omits it, instead of
relying on someone reading the caveat.

**Record literal values exactly.** `known_literals: {channel: [phone, chat, email]}` turns a
silent zero-row result for `'Chat'` into a warning with a suggestion.

**Separate impossible from unusual.** `valid_range` is a hard bound the judge enforces;
`typical_range` is context. A rate of 1.4 is impossible; a rate of 0.4 may just be bad news.

**Write aliases from real questions.** Search past requests for how people say it ("AHT",
"handle time", "talk time"). Longer aliases win over shorter ones, so "first contact
resolution" will not be mistaken for "resolution".

**Date the volatile facts.** Data incidents need `start`/`end`; findings need `date` and
`status`. Mark a finding `superseded` rather than deleting it when a later analysis
replaces it.

## Tier 4 causal DAG (`causal-dag`)

Use one living **`methodology/analytical/causal-dag.md`** node (copy the pattern from the
shipped Acme file). Keep **known / supported / candidate** edge tables, mediator warnings,
standard confounder sets, and an **Evidence Log** section with the `<!-- evidence-log-anchor -->`
marker. Agents may **append** log rows only; structural edits go through review. Pair the
node with `causal-analysis-workflow` and `causal-method-selector` analysis-pattern nodes and
link them from `tiering` and `INDEX.md` after `spa kg index`.

**Keep nodes short.** One concept per node, under 400 lines. Link related nodes instead of
repeating them.

## Things that fail validation

| Problem | Message to look for |
|---|---|
| Required field left out | `missing required field` |
| Id not lowercase, or not the filename | `breaks the id rule` |
| Value outside an enum (`direction`, `unit`, `status`, ...) | `; allowed:` |
| `INDEX.md` not regenerated after adding a node | `` INDEX.md is out of date: run `spa kg index` `` |
| Reference to a node that does not exist | `references unknown node` |
| Path or wikilink in `related` | `must be a bare node id` |
| Type in frontmatter differs from the folder | `does not match directory type` |
| Join written with `on:` | ``(not `on`: YAML reads it as true)`` (use `condition:`) |
| SQL pattern without the mandatory filter | `Missing mandatory filter` |
| `valid_range` not `[low, high]` | ``` `valid_range` must be ``` |
| Stale `last_verified` (fails only with `--fail-stale`) | `last verified N days ago` |
| Draft approved with placeholders left | `fill in the TODO placeholders first` |
