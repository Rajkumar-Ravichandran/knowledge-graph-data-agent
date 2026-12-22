---
id: channel-chat
title: Chat
type: dimension-value
last_verified: 2026-11-24
related: [channel, aht_minutes, aht-mix-shift-2025, partner-b-chat-fcr-drop, vendor-partner-b]
group: channels
available: true
dimension: channel
table: contacts
predicate: c.channel = 'chat'
share: 0.37
---

# Chat

## Profile

In-product messaging. The growth channel: about 31% of contacts in January 2025 and about
45% in December.

## Source column

`contacts.channel = 'chat'`. The literal is lowercase; `'Chat'` matches nothing.

## Causal role

Mostly descriptive. Its growing share is the mix effect behind the 2025 AHT decline
(`aht-mix-shift-2025`). Chat was also the only channel hit by the August 2025 `partner_b`
staffing change, so it is part of that root cause, not a confounder there.

## Key quirks

- Chat AHT (about 7.4 minutes) is flat all year.
- A chat-only problem at one vendor is invisible in that vendor's blended FCR for the first
  week, because chat is only about a third of its volume.

## Source

- `src-generator` — dimension literals and synthetic records.
- `src-profiling` — shares, rates and counts in the profile come from profiling queries.
