---
id: addon-value             # e.g. addon-sso
title: <Add-on name>
type: dimension-value
last_verified: YYYY-MM-DD
related: []
group: add-ons
available: false            # flip to true and add table/predicate once a source exists
---

# <Add-on name>

## Profile

What the add-on is and who buys it.

## Source column

Not in the demo warehouse. Name the source that would hold it (for example a subscription
line-items table keyed by `customer_id`) and say what the agent must answer until then.

## Causal role

Add-ons are bought, so buyers differ from non-buyers. Comparing their support metrics
directly is selection, not effect.

## Key quirks

Bundling, trials, mid-period purchases.
