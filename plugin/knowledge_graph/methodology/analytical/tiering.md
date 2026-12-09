---
id: tiering
title: Request tiers and what each one requires
type: analytical
last_verified: 2026-11-24
related:
  - significance-before-narrative
  - output-format-spec
  - rca-rate-mix
  - program-impact-evaluation
  - causal-dag
  - causal-analysis-workflow
---

## Rule

Classify every request into one of four tiers before doing any work. The tier decides which
steps are mandatory. The KG resolver (`spa kg resolve`) assigns a starting tier; the analyst
may raise it, never lower it.

| Tier | Request shape | Example | Mandatory steps |
|---|---|---|---|
| 1 | Definition or lookup | "What is FCR?" | Read the node. No SQL. Quote the definition, not general knowledge. |
| 2 | One metric, optional one segment or filter, one period | "CSAT for enterprise in Q4 2025" | Resolver, one contract-checked query, caveats from open incidents. |
| 3 | Breakdown, comparison, review or root cause | "Why did FCR drop for partner_b in August?" | Tier 2 plus significance before narrative, rate/mix decomposition, full `output-format-spec`, L1 judge. |
| 4 | Significance, forecast or causal effect as the deliverable | "Did the pilot raise bug FCR?" | Tier 3 plus a written design (method, assumptions, checks) agreed before running, effect with interval, sensitivity check. |

## Why

Tier 1 answered with a query wastes time and risks a stale number replacing a definition.
Tier 3 answered like tier 2 produces a confident number with no test and no decomposition,
which is how most wrong conclusions ship.

## How to apply

- "Why", "drivers", "compare", "versus", "break down" make it tier 3 at least.
- "Significant", "forecast", "caused", "effect of" make it tier 4.
- More than one segment or more than one breakdown dimension makes it tier 3.
- A tier 3 or 4 request about data that does not exist is answered at tier 1: say what is
  missing.
