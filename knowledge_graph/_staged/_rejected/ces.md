---
id: ces
title: CES (customer effort score - not available)
type: lexicon
last_verified: 2026-11-24
related:
- acronym-collisions
- surveys
- csat_rate
term: CES
means: unavailable
aliases:
- ces
- customer effort score
- effort score
staging:
  status: staged
  change_type: new
  target_node: core/lexicon/ces.md
  evidence: Two user questions in one week asked for effort score; the surveys table
    has only csat_score and nps_score columns
  proposed: 2026-11-24
rejected:
  date: '2026-12-22'
  note: Not measured; keep out until the survey asks it.
---

## Meaning

Customer effort score: how easy the customer found it to get help, usually a 1-7 survey
question. The Acme post-contact survey does not ask it, so the warehouse cannot answer it.
Say so, and offer CSAT (`csat_rate`) as the closest measured alternative, labelled as a
different measure.

## Disambiguation

Some teams use CES for "contact escalation share". That is the transfer rate
(`transfer_rate`); if the question is about escalations or transfers, answer with transfer
rate and name the assumption.
