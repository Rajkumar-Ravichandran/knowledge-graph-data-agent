<!--
Template for a domain's README.md (the routing doc). Copy to domains/<domain>/README.md.
README.md files are not nodes: they carry no frontmatter and the validator skips them.
Domain nodes live in typed subdirectories (business-context/, analytical/, sql-patterns/,
segments/, findings/ ...), each with its own _template.md. `spa new-domain` scaffolds this.
-->

# Domain: <name>

## What this domain covers

One paragraph: the team or program, the questions it asks, the decisions it informs.

## Route here when

- Question cues (words, entities, metrics) that mean this domain applies.

## Do not route here when

- Near-miss cues that belong elsewhere, and where they go instead.

## Data availability

What the demo warehouse can answer for this domain, and what it cannot (say "not available"
rather than approximating).

## Nodes

| Node | Type | Use it for |
|---|---|---|
| `node-id` | business-context | ... |

## Related core nodes

Metrics, segments, methodology this domain leans on.
