# Domain: proactive success

## What this domain covers

The success managers who reach out to enterprise accounts *before* they ask for help:
accounts with repeated contacts, unresolved problems or cancellation questions. Questions are
about who to call this month and whether outreach reduced contacts afterwards.

## Route here when

- The question mentions outreach, success managers (CSM in the person sense), "who should we
  call", repeat contacts at enterprise accounts, or quarterly business reviews with customers.

## Do not route here when

- The question is about scoring every account: start at `domains/account-health`, which this
  domain consumes.
- "CSM" means a satisfaction measure: see `acronym-collisions`.

## Data availability

Candidate lists are fully available (contacts per enterprise account, topics, outcomes).
Outreach itself (who was called, when) is not in the warehouse, so outreach impact is "not
available" until an outreach log exists.

## Nodes

| Node | Type | Use it for |
|---|---|---|
| `proactive-success-playbook` | business-context | Trigger rules, cadence, what counts as success |
| `enterprise_repeat_contact_accounts` | sql-pattern | Monthly outreach candidate list |

## Related core nodes

`enterprise`, `plan-enterprise`, `account-health-score`, `topic-cancel`,
`program-impact-evaluation`.
