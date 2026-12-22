---
id: my_dimension            # = filename stem; also used as the SQL column alias, so no hyphens
title: <Dimension name>
type: dimension
last_verified: YYYY-MM-DD
related: []
table: contacts             # table node that holds the column
column: c.my_column         # SQL expression with the table alias; becomes a GROUP BY
values: []                  # every literal, exactly as stored; the resolver matches these
---

## Definition

Breakdown by `c.my_column`. Values: ...

<!--
Every node in a `dimensions/` directory is a group-by candidate for the SQL builder and for
`spa rca`, so only add real, queryable columns here. Per-value documentation (profiles,
quirks, causal role) belongs in `dimension-values/<group>/`.
-->
