---
id: my-incident             # filename may add a date prefix
title: <What broke, and the dates>
type: data-incident
last_verified: YYYY-MM-DD
related: []
affects_metrics: []         # metric ids; the resolver and RCA warn when a question's window overlaps
start: YYYY-MM-DD
end: YYYY-MM-DD
status: open                # open | resolved | monitoring
---

## Impact

Which tables, rows and metrics are affected, by how much, and how it shows up in a result.

## Detection

How to spot it in the data (a query or a pattern-level check).

## Workaround

What an analyst must do until it is fixed: exclude, flag, adjust. Say whether rows will be
backfilled.
