---
name: new-domain
description: Adapt this template to a different business domain (sales, logistics, product analytics, finance operations) by scaffolding a new knowledge graph domain with `spa new-domain`, then authoring tables, metrics, segments, lexicon and SQL patterns, wiring a warehouse adapter and writing golden eval prompts. Use for "use this for my data", "set up a new domain", "replace the Acme demo", "build a new solution on this template".
---

# new-domain

The agent layer (routing, gates, skills, hooks) is domain-agnostic. A new domain means new
KG content, a warehouse connection and eval prompts. The code does not change.

## Steps

1. **Scaffold.**

   ```bash
   spa new-domain <domain_id>
   ```

   This creates a KG skeleton for the domain (typed directories with templates) and stub
   eval entries. Run `spa new-domain --help` for options.
2. **Tables first.** For each warehouse table, write a `table` node: `full_name`, `alias`,
   `grain`, `date_column`, `columns` (every column you will query, with a description),
   `mandatory_filters` (test data, soft deletes, partitions), `known_literals` for
   categorical columns, and `joins`. The query contract is generated from these nodes, so
   they are the most important thing to get right.
3. **Metrics.** One `metric` node per metric: `table`, `numerator`, optional `denominator`,
   `unit`, `direction`, `valid_range`, `typical_range`, `min_volume`, `date_column`, and
   `aliases` for every name people use.
4. **Segments, dimensions, lexicon.** Encode the named filters, breakdown columns and
   jargon your stakeholders use.
5. **SQL patterns.** Add three or four vetted queries for the common shapes (trend, breakdown,
   rate/mix inputs).
6. **Validate.**

   ```bash
   spa kg validate --strict
   ```

7. **Connect the warehouse.** Select a backend in `spa.sql.backends` (DuckDB is built in;
   cloud warehouse adapters are stubs to complete). Read connection settings from
   environment variables only. Never commit them.
8. **Golden prompts.** Add 10 to 15 questions with gold SQL to `eval/`, then:

   ```bash
   spa eval
   ```

9. **Scan before publishing.**

   ```bash
   spa scan
   ```

10. **Retire the demo** (optional): remove the Acme nodes once your domain passes eval.

## Do

- Start with the five or six metrics people actually ask about.
- Write caveats from real incidents; they are what keeps answers honest.
- Keep ids lowercase with underscores or hyphens, matching the file name.

## Don't

- Don't hard-code metric formulas in Python; the KG is the registry.
- Don't put credentials, hostnames or account identifiers in the KG or in config files.
- Don't edit `AGENTS.md` routing for domain content; domain knowledge belongs in the KG.

## Output

A list of created nodes, the `spa kg validate` result and the `spa eval` scorecard.
