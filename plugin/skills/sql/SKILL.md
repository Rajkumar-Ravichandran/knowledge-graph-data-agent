---
name: sql
description: Write and run read-only SQL against the support warehouse through the contract-checked executor. Use for any query or data pull - "query the contacts table", "pull the numbers for", "write the SQL for", "how many contacts", "break down by channel". Requires a kg_resolution.md from kg-resolver first.
---

# sql

## When to use

Any time you need rows from the warehouse that `spa metric` or `spa rca` does not already
produce. Prefer those commands when they fit; they encode the metric formulas for you.

## Steps

1. **Confirm the gate.** `$SPA_SCRATCH/kg_resolution.md` exists and covers this query. If
   not, run `kg-resolver` first.
2. **Start from a pattern.** Look for a fitting node in `knowledge_graph/core/sql-patterns/`
   and adapt it rather than writing from scratch.
3. **Write the query** using only what the resolution lists:
   - table names and aliases from the table nodes (`contacts c`, `agents a`, `customers cu`,
     `surveys s`);
   - every mandatory filter for every table in the query (for example `c.is_test = FALSE`);
   - join conditions exactly as given in the table nodes' `joins`;
   - string literals from `known_literals` (lowercase: `'chat'`, not `'Chat'`);
   - the metric's own `date_column` for date filters.
4. **Run it** through the executor:

   ```bash
   spa sql "SELECT ... FROM contacts c WHERE c.is_test = FALSE AND ..."
   spa sql --file "$SPA_SCRATCH/q_fcr_by_vendor.sql"
   ```

   In Python:

   ```python
   from spa.sql.executor import run_sql

   result = run_sql(sql)          # raises UnsafeSQLError or ContractViolation
   df, warnings = result.df, result.warnings
   ```
5. **Read contract messages.** A rejection names the problem (missing mandatory filter,
   unknown column, unknown literal, mutating statement). Fix the SQL and rerun. Warnings
   (for example an unknown literal) must be resolved or explained, not ignored.
6. **Sanity-check results** against the metric's `valid_range` and `typical_range`, and
   check volumes against `min_volume`.
7. **Save** the final SQL next to the result in `$SPA_SCRATCH` so the evidence is traceable.

## Do

- Use explicit date bounds (`BETWEEN DATE '2025-08-04' AND DATE '2025-08-17'`).
- Aggregate in SQL; return small result sets.
- Return the volume alongside every rate so significance can be checked.

## Don't

- Don't run mutating statements. They are rejected by the executor and blocked by a hook.
- Don't bypass the executor (no direct `duckdb.connect`, no other clients) or remove a
  mandatory filter to get past the contract.
- Don't `SELECT *` from fact tables.
- Don't reuse column names you have not seen in a table node.

## Output

The SQL, the result table (or a summary for large results), row count, and any contract
warnings with how you handled them.
