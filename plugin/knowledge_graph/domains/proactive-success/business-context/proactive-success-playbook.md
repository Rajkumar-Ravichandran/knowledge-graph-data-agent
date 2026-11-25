---
id: proactive-success-playbook
title: Proactive success outreach playbook
type: business-context
last_verified: 2026-11-24
related: [enterprise, plan-enterprise, account-health-score, enterprise_repeat_contact_accounts, plan-entitlements]
---

## Context

Each enterprise account has a named success manager. On the first business day of each
month the team pulls the outreach list:

1. Enterprise accounts with three or more contacts in the previous calendar month
   (between about 25 and 60 accounts a month in the demo data, out of about 790).
2. Any enterprise account with a cancellation contact in the previous month.
3. Any account the health score puts "at risk" (`account-health-score`).

Each listed account gets a call within ten business days. Success is fewer contacts in the
following 60 days, with no rise in cancellation contacts.

## Why it matters for analysis

- Accounts are listed *because* they had an unusually busy month, so their next months will
  look quieter even with no outreach (regression to the mean). Judging outreach by the
  listed accounts' before/after is biased; compare with listed accounts that were not
  reached, or randomise call order (`program-impact-evaluation`).
- The outreach log is not in the warehouse, so impact cannot be measured yet.

## Source

`src-cs-playbook` in `SOURCES.md`.
