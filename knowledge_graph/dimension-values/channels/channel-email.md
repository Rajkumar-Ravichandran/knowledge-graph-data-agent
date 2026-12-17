---
id: channel-email
title: Email
type: dimension-value
last_verified: 2026-11-24
related: [channel, aht_minutes]
group: channels
available: true
dimension: channel
table: contacts
predicate: c.channel = 'email'
share: 0.18
---

# Email

## Profile

Asynchronous requests through the support inbox. The smallest channel (about 18%), and
slowly losing share to chat.

## Source column

`contacts.channel = 'email'`.

## Causal role

Descriptive. Shortest handle time (about 5.3 minutes) because agents answer in one pass.

## Key quirks

- Email CSAT runs about a point above phone and chat. That gap is inside noise for any
  single month.
- Email was the least-used channel during the login outage (about 15% of the extra
  contacts).

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
