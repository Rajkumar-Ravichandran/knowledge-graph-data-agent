---
id: customer_reach
title: Unique customers contacting support
type: metric
last_verified: 2026-12-16
related: [contacts, customers, enterprise, plan_tier]
aliases: [customer reach, unique customers, distinct customers, customers contacted support, customers who contacted support, customers contacting support, number of unique customers]
table: contacts
numerator: COUNT(DISTINCT c.customer_id)
volume: COUNT(DISTINCT c.customer_id)
unit: count
direction: neutral
valid_range: [0, 1000000]
typical_range: [0, 100000]
min_volume: 1
date_column: c.contact_date
---

## Definition

Number of distinct customers with at least one non-test support contact in the selected period.

## Caveats

- Count distinct customer IDs from `contacts`; counting rows returns contacts, not customers.
- Apply the mandatory `is_test = FALSE` filter before counting customers.
- Customer-level segments such as enterprise require the `customers` table join.

## Source

- `src-generator` — metric columns and synthetic outcomes are generated here.
- `src-profiling` — typical ranges and reported metric values come from the profiling queries.
