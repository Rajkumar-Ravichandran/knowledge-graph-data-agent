---
id: csat-tracks-fcr
title: CSAT is driven by resolution - 85% when resolved, 34% when not
type: finding
last_verified: 2026-11-24
related: [csat_rate, fcr_rate, csat_by_resolution_outcome, survey-metric-diagnosis, quality-resolved-first-contact]
finding_type: trend
date: 2025-12-20
status: active
metrics: [csat_rate, fcr_rate]
segments: []
direction: flat
---

## Summary

Across 2025, surveyed contacts that were resolved first time scored about 85% top-two box;
unresolved ones about 34%. With about 71% of contacts resolved, this alone reproduces the
blended CSAT of about 70%. Channel, plan and vendor add little once resolution is known:
vendor CSAT differences mirror vendor FCR differences.

## Evidence

- `csat_by_resolution_outcome` for 2025: resolved about 85.4%, unresolved about 34.1%.
- `nps_by_vendor`: `partner_b` CSAT about 68% against 71-72% for the others, the same
  ordering as FCR.
- Monthly CSAT moved between about 69% and 73% with no trend, matching flat monthly FCR.

## Implications

- Explain CSAT moves through FCR first (`survey-metric-diagnosis`).
- A one-point FCR gain is worth about half a point of CSAT (0.85 - 0.34 = 0.51 per unit of
  FCR).

## Source

- `src-profiling` — reported rates, counts and comparison windows come from profiling queries.
- `src-ops-interviews` — operational explanations and reported changes.
