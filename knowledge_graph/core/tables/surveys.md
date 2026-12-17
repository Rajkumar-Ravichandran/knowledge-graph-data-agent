---
id: surveys
title: Surveys (one row per post-contact survey response)
type: table
last_verified: 2026-11-24
related: [contacts, csat_rate, nps, survey-gap-2025-12]
full_name: surveys
alias: s
grain: one row per survey_id; at most one survey per contact
date_column: response_date
refresh: daily
columns:
  survey_id: Primary key.
  contact_id: Foreign key to contacts.
  response_date: Date the customer answered (DATE); 0-3 days after the contact.
  csat_score: Satisfaction score, 1 to 5.
  nps_score: Likelihood to recommend, 0 to 10.
joins:
  - table: contacts
    condition: s.contact_id = c.contact_id
---

## Purpose

Survey responses. CSAT and NPS are computed here, dated by `response_date`.

## Caveats

- Roughly 18% of contacts are surveyed. Check volume before comparing small segments.
- Survey metrics are dated by response, not by contact. A weekly CSAT and a weekly FCR
  cover slightly different contacts.
- See the `survey-gap-2025-12` data incident: no rows for 2025-12-01 to 2025-12-03.

## Source

- `src-generator` — table structure, columns and synthetic records are generated here.
