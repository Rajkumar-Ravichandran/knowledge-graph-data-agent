# Domain: account health

## What this domain covers

The customer-success view of support: which accounts are struggling, judged by how often
they contact support, what about, and how those contacts went. It feeds the
proactive-success team's outreach list.

## Route here when

- The question is about accounts or customers as units: "which customers", "at-risk
  accounts", "contacts per customer", "health score", "churn risk".
- Cancellation contacts are discussed as a risk signal.

## Do not route here when

- The question is about agent or vendor performance: see `domains/agent-hub` or the vendor
  nodes.
- The question asks for actual churn or revenue: not in the warehouse. Say so.

## Data availability

Contacts, topics (including `cancel`), outcomes and surveys per `customer_id`, plus plan,
region and signup date. No revenue, renewals, product usage or churn outcomes.

## Nodes

| Node | Type | Use it for |
|---|---|---|
| `account-health-score` | business-context | The support-side health score: inputs, weights, bands |
| `account_contact_intensity` | sql-pattern | Contacts, cancel contacts and unresolved contacts per account |

## Related core nodes

`customer`, `customers`, `plan_tier`, `topic-cancel`, `enterprise`, `new_customers`,
`proactive-success-playbook`.
