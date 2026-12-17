---
id: survey_response
title: Survey response (one post-contact survey answer)
type: entity
last_verified: 2026-11-24
related: [surveys, contacts, csat_rate, nps, survey-program, survey-gap-2025-12]
primary_table: surveys
key: survey_id
---

# Survey response

## Definition

The customer's answer to the survey sent after a contact: one satisfaction score (1-5) and
one likelihood-to-recommend score (0-10).

## Identifiers

- `surveys.survey_id`: primary key.
- `surveys.contact_id`: the contact it rates. Join to `contacts` for channel, topic, vendor.

## Attached metrics

`csat_rate` and `nps`, both dated by `response_date`.

## Key quirks

- About 18% of non-test contacts get a response, so survey metrics need roughly five times
  the contact volume of operational metrics to reach the same precision.
- Responses arrive zero to three days after the contact, so the last few days of any
  period are under-filled until the following week; responses for late-December 2025
  contacts land in January 2026.
- No rows exist for 2025-12-01 to 2025-12-03 (`survey-gap-2025-12`).

## Source

- `src-generator` — entity keys and table relationships are defined by the synthetic warehouse generator.
