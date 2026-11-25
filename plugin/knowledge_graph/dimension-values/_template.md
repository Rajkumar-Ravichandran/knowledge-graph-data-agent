---
id: group-value             # = filename stem; prefix with the group so ids stay globally unique
title: <Value name>
type: dimension-value
last_verified: YYYY-MM-DD
related: []                 # the column-level dimension node, metrics where the value matters
group: channels             # the directory name under dimension-values/
available: true             # false when the warehouse has no column for it yet
dimension: channel          # optional: the queryable `dimension` node this is a value of
table: contacts             # optional when available is false
predicate: c.channel = 'chat'   # optional: SQL predicate that selects the value
share: 0.37                 # optional: approximate share of non-test contacts, 2025
---

# <Value name>

## Profile

What the value is and how it gets populated.

## Source column

The table, column and exact literal. For `available: false`, say what source would provide
it, and what the agent must answer until then ("not available in this warehouse").

## Causal role

Is it a lever the support org can move, a confounder to control for, or purely descriptive?
Tier 4 causal work reads this section.

## Key quirks

Values that look equivalent but are not, renames, periods where the population shifted.

<!--
Why a separate facet: every node under `dimensions/` is a group-by candidate for the SQL
builder and for `spa rca`. Value catalogs live here so they never become a GROUP BY.
-->
