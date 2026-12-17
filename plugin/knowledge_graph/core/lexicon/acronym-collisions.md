---
id: acronym-collisions
title: Acronyms and words with more than one meaning
type: lexicon
last_verified: 2026-11-24
related: [acme-glossary, itt-method, program-fcr-uplift-measurement, partner-channel-overview, team, topic, plan_tier]
term: acme-acronym-collisions
means: glossary
aliases: []
---

## Meaning

Words that mean different things to different Acme teams. When one appears, pick the meaning
from the cue in the question. When there is no cue, ask; do not guess. The resolver does not
act on this node; the agent reads it when a question contains one of these words.

## Disambiguation

| Word | Meaning A | Meaning B | Cue for A | Cue for B | No cue: ask |
|---|---|---|---|---|---|
| ITT | Intention to target (`itt-method`): metric versus target on a 100 scale. | Intent-to-treat: experiment analysis that keeps everyone in the group they were assigned to (`program-fcr-uplift-measurement`). | "target", "scorecard", "green/amber/red" | "program", "pilot", "treatment", "rollout" | "Do you mean performance against target, or the program evaluation?" |
| billing | The `billing` contact topic (why the customer called). | The `billing` agent team (who handled it). | "contacts about", "reason", "topic" | "agents", "team", "queue" | "Billing topic or billing team?" |
| tier | Agent team tier: `tier1`, `tier2`. | Customer plan tier: basic, pro, enterprise. | "agents", "escalation" | "customers", "plan", "enterprise" | "Agent tier or plan tier?" |
| partner | An outsourcing vendor (`partner_a`, `partner_b`). | A reseller that brings in customers (`partner-channel` domain; not in the warehouse). | "agents", "vendor", "BPO" | "referred", "reseller", "sourced" | "Support vendor or sales partner?" |
| channel | Contact channel: phone, chat, email. | Acquisition channel: how the customer was won (not in the warehouse). | "contacts", "support" | "signup", "marketing", "acquired" | Default to contact channel and state the assumption. |
| CSAT | Top-two-box rate (`csat_rate`, the Acme standard). | Mean score on the 1-5 scale. | Default | "average score", "mean" | Report the rate and say which one it is. |
| RR | Resolution rate, an alias of `fcr_rate`. | Survey response rate (responses divided by contacts, about 18%). | "resolved", "agents" | "survey", "coverage" | "Resolution or survey response rate?" |
| TR | Transfer rate (`transfer_rate`). | Time to resolve (not in the warehouse). | "transfers", "queue" | "hours", "days", "how long" | "Transfer rate or time to resolve?" |
| CSM | Customer success manager (a person on the proactive-success team). | Customer satisfaction measure (people mean CSAT). | "account", "outreach", "owner" | "score", "survey" | "A person or a metric?" |
| SLA | Contractual terms with a vendor (`vendor-*` nodes). | Service level: share of contacts answered within a time. Not in the warehouse. | "contract", "vendor", "penalty" | "answered within", "seconds" | Say service level is unavailable; offer the vendor terms. |
| NPS | Transactional NPS after a support contact (`nps`, the only one here). | Relationship NPS from the annual customer survey (not in the warehouse). | Default | "annual", "relationship", "brand" | Report transactional NPS and name it as such. |
| AHT | Handle time per contact, all channels blended (`aht_minutes`). | Talk time only, phone only. | Default | "talk time", "phone only" | Report blended AHT and offer the phone cut. |

## Source

- `src-ops-interviews` — support terms and their operational meanings.
