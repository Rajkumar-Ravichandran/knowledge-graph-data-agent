---
id: acme-glossary
title: Acme Support operations glossary
type: lexicon
last_verified: 2026-11-24
related: [acronym-collisions, bpo, queue, deflection, contacts, surveys, itt-method]
term: acme-support-glossary
means: glossary
aliases: []
---

## Meaning

The everyday vocabulary of the Acme Support organisation and what each word maps to in the
demo warehouse. This node is a reference table: it has no aliases, so the resolver never acts
on it. Terms that the resolver must act on have their own lexicon node (`bpo`, `queue`,
`deflection`). Ambiguous acronyms are in `acronym-collisions`.

## Terms

| Term | Means at Acme | Maps to |
|---|---|---|
| contact | One customer request on one channel, handled by one agent. | `contact` entity, `contacts` table |
| ticket, case | Older words for a contact. Same thing. | `contacts` |
| channel | How the customer reached support: phone, chat or email. | `channel` dimension |
| topic, reason | Why the customer reached out: billing, login, bug, how_to, cancel. | `topic` dimension |
| handle time | Agent time on the contact, including wrap-up. Stored in seconds. | `aht_minutes` (divide by 60) |
| wrap-up, after-contact work | Notes and follow-up after the customer leaves. Not stored separately; it is inside `handle_seconds`. | `aht_minutes` |
| resolved first time | Closed without the customer coming back. | `fcr_rate` |
| warm transfer, handoff | Contact passed to another queue during handling. | `transfer_rate` |
| queue, skill group | The routing group an agent serves. | `team` dimension |
| tier 1 / tier 2 | Front-line and escalation agent teams. Not plan tiers. | `team` values `tier1`, `tier2` |
| vendor, BPO, outsourcer | The employer of the agent when it is not Acme. | `vendor` dimension, `outsourced` segment |
| plan, tier, package | What the customer pays for: basic, pro or enterprise. | `plan_tier` dimension |
| top-two box | Share of survey answers scoring 4 or 5. | `csat_rate` |
| promoter / passive / detractor | NPS bands: 9-10 / 7-8 / 0-6. | `nps` |
| response lag | Days between a contact and its survey answer (0-3). | `surveys.response_date` |
| QA traffic, test contacts | Synthetic contacts from the quality team. Always excluded. | `contacts.is_test` |
| glide path | Month-by-month targets that step towards the annual target. | `TARGETS.md` |
| ITT | Intention to target: performance against target on a 100 scale. Also see `acronym-collisions`. | `itt-method` |
| business review | The weekly or monthly metric readout to leadership. | `monthly-business-review` |
| deflection | Contacts avoided through self-service. Not available. | `deflection` |
| backlog, occupancy, service level, wait time | Workforce and queue measures. Not in the demo warehouse; say so. | unavailable |

## Source

- `src-ops-interviews` — support terms and their operational meanings.
