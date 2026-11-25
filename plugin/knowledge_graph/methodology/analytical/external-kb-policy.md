---
id: external-kb-policy
title: How to treat knowledge from outside this graph
type: analytical
last_verified: 2026-11-24
related: [output-format-spec, partner-channel-proxy-policy, acme-glossary]
---

## Rule

The knowledge graph and the warehouse are the only sources of truth for definitions, targets
and numbers. Anything else (a pasted spreadsheet, a slide, a chat message, a web page, the
model's general knowledge) is *external* and must be labelled as such, never merged silently.

## Why

Generic industry definitions often differ from Acme's. "CSAT" elsewhere is often a mean
score; at Acme it is a top-two-box rate. An answer that blends the two is wrong in a way the
reader cannot see.

## How to apply

- **Definitions:** use the metric node. If a user's definition differs, compute Acme's and
  name the difference; do not switch definitions without saying so.
- **Numbers from outside:** quote them with their source ("per the slide you shared ...") and
  keep them out of `## Evidence`, which only holds query results.
- **General knowledge** ("industry-typical FCR is 70-75%") may frame an answer but never
  replaces a query, and is marked as general knowledge.
- **Durable new facts** go through the staged review flow (`_staged/`), with the source in
  `evidence`. The agent never edits live nodes mid-analysis.
