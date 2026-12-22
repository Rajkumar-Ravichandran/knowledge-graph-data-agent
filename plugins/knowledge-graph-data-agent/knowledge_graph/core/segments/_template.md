---
id: my_segment              # = filename stem; lowercase, digits, _ and -
title: <Segment name>
type: segment
last_verified: YYYY-MM-DD
related: []                 # bare node ids: the table, dimensions it slices, sibling segments
aliases: []                 # words people use for it; the resolver matches these
table: customers            # table node whose alias the filter uses
filter: cu.plan_tier = 'enterprise'   # one SQL predicate, written with table aliases
---

## Definition

Who is in the segment, in one sentence, and roughly what share of contacts it covers.

## Caveats

- Volume: will weekly survey metrics fall below `min_volume`?
- Filter quirks: does the predicate need columns from another table (for example `c.` from
  `contacts`)? Say so, because the segment then only works where that table is joined.
- Overlaps with other segments, so nobody adds two segments and double counts.
