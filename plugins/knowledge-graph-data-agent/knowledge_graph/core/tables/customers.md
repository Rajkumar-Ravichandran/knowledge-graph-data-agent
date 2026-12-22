---
id: customers
title: Customers (one row per customer account)
type: table
last_verified: 2026-11-24
related: [contacts, plan_tier, region, enterprise, self_serve]
full_name: customers
alias: cu
grain: one row per customer_id
date_column: signup_date
freshness_column: none   # dimension: its dates stop moving, so freshness is not tracked
refresh: daily
columns:
  customer_id: Primary key.
  signup_date: Account creation date (DATE).
  region: NA, EMEA, APAC or LATAM (uppercase).
  plan_tier: basic, pro or enterprise (lowercase).
known_literals:
  region: [NA, EMEA, APAC, LATAM]
  plan_tier: [basic, pro, enterprise]
joins:
  - table: contacts
    condition: c.customer_id = cu.customer_id
---

## Purpose

Customer dimension. Join to `contacts` to segment support metrics by plan or region.

## Caveats

- `region` is uppercase while `plan_tier` is lowercase.

## Source

- `src-generator` — table structure, columns and synthetic records are generated here.
