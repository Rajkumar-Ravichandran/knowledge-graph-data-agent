---
id: contact
title: Contact (one customer request handled by one agent)
type: entity
last_verified: 2026-11-24
related: [contacts, surveys, contact_volume, fcr_rate, transfer_rate, aht_minutes, customer, agent]
primary_table: contacts
key: contact_id
---

# Contact

## Definition

One request from a customer, opened on one channel and handled by one agent. It is the unit
every operational metric counts.

## Identifiers

- `contacts.contact_id`: primary key.
- `surveys.contact_id`: at most one survey per contact.

## Attached metrics

`contact_volume`, `fcr_rate`, `transfer_rate` and `aht_minutes` are computed per contact and
dated by `contact_date`. `csat_rate` and `nps` attach through the survey, dated by
`response_date`.

## Key quirks

- A transfer does not create a second contact; it sets `transferred = TRUE` on the same row.
- About 0.5% of rows are QA test traffic (`is_test = TRUE`, handle time of one second). The
  query contract rejects any query that does not exclude them.
- A contact has no product or account context beyond `customer_id`; plan and region come
  from `customers`.

## Source

- `src-generator` — entity keys and table relationships are defined by the synthetic warehouse generator.
