---
id: customer
title: Customer (an Acme Support customer account)
type: entity
last_verified: 2026-11-24
related: [customers, contacts, plan_tier, region, enterprise, self_serve, account-health-score]
primary_table: customers
key: customer_id
---

# Customer

## Definition

One business account that buys the Acme help desk product and contacts support. Accounts,
not individual end users, are the unit: several people at one account share a `customer_id`.

## Identifiers

- `customers.customer_id`: primary key; 8,000 accounts in the demo data.
- `contacts.customer_id`: the account that opened the contact.

## Attached metrics

Contact rate per account (contacts divided by accounts), and every `contacts` or `surveys`
metric cut by `plan_tier` or `region`.

## Key quirks

- `plan_tier` and `region` are current values. A customer that upgraded mid-year has all
  of its history reported under the new tier.
- `signup_date` runs to the end of 2025, and many accounts contacted support before their
  recorded signup date. Treat tenure-at-contact below zero as unknown, not as "new".
- Every account contacted support at least once in 2025 (about 9.7 contacts per account),
  so "accounts with a contact" is not a useful engagement measure here.

## Source

- `src-generator` — entity keys and table relationships are defined by the synthetic warehouse generator.
