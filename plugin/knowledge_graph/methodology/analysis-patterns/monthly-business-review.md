---
id: monthly-business-review
title: Monthly business review (scorecard against target)
type: analysis-pattern
last_verified: 2026-11-24
related: [itt-method, operating-calendar, data-freshness-policy, significance-policy, output-format-spec]
analyzes: [contact_volume, fcr_rate, transfer_rate, aht_minutes, csat_rate, nps]
---

## When to use

The monthly readout to leadership: every headline metric against target, with what changed
and why. Tier 3. The weekly version is the same with complete Sunday-to-Saturday weeks.

## Steps

1. **Completeness.** Run on the fourth day of the month or later, so survey responses for the
   prior month are in (`data-freshness-policy`).
2. **Scorecard.** For each metric: actual, prior month, change, target (from `TARGETS.md`),
   ITT and status (`itt-method`). `spa.analytics.business_review` builds this table.
3. **Significance** on every month-over-month change; label non-significant changes "flat".
4. **Explain** the one to three largest significant moves with `rca-rate-mix` or
   `volume-spike-triage`. Everything else gets one line.
5. **Segments.** Repeat the scorecard for enterprise, self-serve and outsourced when volumes
   allow (monthly survey metrics only for segments above `min_volume`).

## Output

Scorecard table first, then "what moved and why", then open incidents and caveats.

## Pitfalls

- Colouring NPS with the ratio ITT formula (negative targets invert it).
- Calling October 2025 volume "above plan" without naming the login outage week.
- Reporting December 2025 CSAT without the survey-gap caveat.
