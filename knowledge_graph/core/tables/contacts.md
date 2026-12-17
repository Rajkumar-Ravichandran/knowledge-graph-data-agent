---
id: contacts
title: Contacts (one row per customer support contact)
type: table
last_verified: 2026-11-24
related: [agents, customers, surveys, contact_volume, fcr_rate, transfer_rate, aht_minutes]
full_name: contacts
alias: c
grain: one row per contact_id
date_column: contact_date
refresh: daily
columns:
  contact_id: Primary key.
  customer_id: Foreign key to customers.
  agent_id: Foreign key to agents.
  contact_date: Date the contact was opened (DATE).
  channel: phone, chat or email (lowercase).
  topic: billing, login, bug, how_to or cancel (lowercase).
  handle_seconds: Agent handle time in seconds.
  resolved_first_contact: TRUE when resolved without a follow-up contact.
  transferred: TRUE when the contact was transferred to another queue.
  is_test: TRUE for synthetic QA traffic. Always exclude.
mandatory_filters:
  - column: is_test
    sql: c.is_test = FALSE
    reason: QA traffic has 1-second handle times and distorts every metric.
known_literals:
  channel: [phone, chat, email]
  topic: [billing, login, bug, how_to, cancel]
joins:
  - table: agents
    condition: c.agent_id = a.agent_id
  - table: customers
    condition: c.customer_id = cu.customer_id
  - table: surveys
    condition: s.contact_id = c.contact_id
---

## Purpose

The fact table for support operations. Volume, resolution, transfer and handle-time metrics
are all computed here.

## Caveats

- `is_test = TRUE` rows are QA traffic. The query contract rejects any query on this table
  that does not filter them out.
- `channel` and `topic` values are lowercase. `'Chat'` matches nothing.

## Source

- `src-generator` — table structure, columns and synthetic records are generated here.
