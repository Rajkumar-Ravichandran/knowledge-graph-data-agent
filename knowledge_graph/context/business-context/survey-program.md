---
id: survey-program
title: The post-contact survey program
type: business-context
last_verified: 2026-11-24
related: [surveys, csat_rate, nps, survey_response, survey-gap-2025-12, survey_coverage_daily]
---

## Context

Every non-test contact is eligible for a two-question survey sent when the contact closes:
satisfaction on a 1-5 scale and likelihood to recommend on 0-10. About 18% respond, within
zero to three days. QA test contacts are never surveyed.

CSAT is reported as the top-two-box rate (4 or 5), never as a mean score. NPS is
transactional: it rates the support interaction, not the brand.

## Why it matters for analysis

- Survey metrics are dated by response, so the last three days of a period fill in late.
  Wait until the third day after period end before reporting a final CSAT.
- Satisfaction is driven mostly by resolution (`csat-tracks-fcr`), so explain CSAT moves
  through FCR first.
- Ingestion can fail silently; check daily coverage (`survey_coverage_daily`) before
  interpreting a move.

## Source

`src-survey-vendor` in `SOURCES.md`.
