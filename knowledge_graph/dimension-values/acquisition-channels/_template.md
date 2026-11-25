---
id: acquisition-value       # e.g. acquisition-marketplace
title: <Acquisition channel>
type: dimension-value
last_verified: YYYY-MM-DD
related: [acronym-collisions]
group: acquisition-channels
available: false
---

# <Acquisition channel>

## Profile

How customers in this channel found and bought the product.

## Source column

Not in the demo warehouse. Would be a column on `customers` set at signup.

## Causal role

Fixed at signup, so a clean pre-treatment covariate for causal work once it exists.

## Key quirks

"Channel" here is not the contact channel; see `acronym-collisions`.
