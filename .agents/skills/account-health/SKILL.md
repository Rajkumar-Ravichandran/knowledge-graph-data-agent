---
name: account-health
description: Routing layer for account managers' portfolios and customer account health - health distribution across a portfolio, at-risk accounts, support experience by plan tier or region, an account manager's book. Use when a question names an account manager, a customer id, "my accounts", "my portfolio", "at-risk customers", "health score", or enterprise account support experience. Routes to metric, SQL and RCA skills using knowledge_graph/domains/account-health.
---

# account-health

A routing layer. It classifies the account-level question, loads the account-health rules
and hands off to `metrics`, `sql`, `rca` or `stats`.

## When to use

The question is about customer accounts as units: an account manager's book, the health of a
portfolio, specific accounts, or support experience for a set of accounts. Contact-level
operations questions without an account angle go straight to `metrics`.

## Domain rules

Read `knowledge_graph/domains/account-health/` before answering. It defines the health
score inputs and bands, how accounts are assigned to account managers, and which plan tiers
are managed. If the directory is missing, answer only from the `customers` and `contacts`
table nodes and say that no health score is defined.

## Routing rules

| Type | Question shape | Route | Notes |
|---|---|---|---|
| AC-1 Portfolio | "How healthy is my portfolio?" | `metrics` per account, grouped by health band | Needs the account manager's identity; ask if unknown |
| AC-2 At-risk | "Which accounts are at risk?" | `sql` with the health inputs | Rank by risk, show the inputs that drove it |
| AC-3 Support experience | "How is support for enterprise accounts?" | `metrics` with the `enterprise` segment | Segment ids from `knowledge_graph/core/segments/` |
| AC-4 Account deep dive | "What is going on with customer C42?" | `sql` over the account's contacts and surveys | Contacts, topics, transfers and CSAT over time |
| AC-5 Change | "Why did health drop for EMEA accounts?" | `rca` on the health inputs | Decompose by region, plan tier and topic |

## Gates

1. **Resolver.** As for every data question.
2. **Health score from the KG only.** Never invent a score or its weights. No domain node, no
   score.
3. **Volume.** Account-level rates below the floor are "insufficient volume".
4. **Least exposure.** Use customer ids in shared output; no contact details or free text
   that could identify a person.
5. **Advice stays in scope.** Report risk signals and their evidence. Recommending commercial
   action (discounts, contract changes) is outside the agent's remit.

## Output

The standard output format. Portfolio answers include the band distribution with counts;
account lists include the driving inputs and volumes for every account listed.
