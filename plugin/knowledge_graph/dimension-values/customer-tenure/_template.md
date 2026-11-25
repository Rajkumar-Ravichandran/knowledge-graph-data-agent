---
id: customer-tenure-band    # e.g. customer-tenure-0-89d
title: <Band label>
type: dimension-value
last_verified: YYYY-MM-DD
related: [customers]
group: customer-tenure
available: true
table: customers
predicate: date_diff('day', cu.signup_date, c.contact_date) BETWEEN <lo> AND <hi>
share: 0.0
---

# <Band label>

## Profile

Who is in the band. Tenure is measured at the contact date, not today.

## Source column

Derived: `date_diff('day', cu.signup_date, c.contact_date)`. Needs `contacts` joined to
`customers`. There is no tenure column and no `dimension` node, so it is not an RCA
candidate; filter with the predicate.

## Causal role

Usually a confounder (newer customers ask more how-to questions).

## Key quirks

Bands with negative tenure, boundary choices.
