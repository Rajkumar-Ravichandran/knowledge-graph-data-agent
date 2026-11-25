---
id: channel-value           # file `sms.md` would be `channel-sms.md` with id `channel-sms`
title: <Channel name>
type: dimension-value
last_verified: YYYY-MM-DD
related: [channel]
group: channels
available: true
dimension: channel
table: contacts
predicate: c.channel = '<literal>'
share: 0.0
---

# <Channel name>

## Profile

How customers use this channel and which topics it carries.

## Source column

`contacts.channel = '<literal>'` (lowercase).

## Causal role

Channel is chosen by the customer, so it confounds comparisons of AHT and FCR across
vendors or periods. Control for it; do not treat it as a lever unless routing changed.

## Key quirks

Handle-time norms, survey response differences, share trend.
