---
id: migration-value         # e.g. migration-region-move
title: <Migration type>
type: dimension-value
last_verified: YYYY-MM-DD
related: []
group: migration-types
available: false
---

# <Migration type>

## Profile

What changed for the customer (plan, data, platform) and when.

## Source column

Not in the demo warehouse. Would be an event table keyed by `customer_id` with an effective
date, so analyses can split contacts before and after the migration.

## Causal role

Migrations are events, which makes them natural candidates for event-study designs once the
data exists.

## Key quirks

Snapshot columns (like `plan_tier`) overwrite history; you cannot reconstruct migrations
from them.
