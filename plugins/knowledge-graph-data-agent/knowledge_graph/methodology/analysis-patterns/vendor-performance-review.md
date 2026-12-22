---
id: vendor-performance-review
title: Monthly vendor performance review
type: analysis-pattern
last_verified: 2026-11-24
related: [metric_by_vendor_channel, transfer_rate_by_team, nps_by_vendor, vendor-model, simpsons-paradox-guard, partner-b-structural-fcr-gap]
analyzes: [fcr_rate, transfer_rate, aht_minutes, csat_rate, nps]
---

## When to use

"How are the vendors doing?" or the monthly vendor scorecard. Tier 3.

## Steps

1. **Scorecard.** FCR, transfer rate and AHT by vendor for the month (`metric_by_vendor_channel`
   without the channel split); CSAT and NPS by vendor for the month (`nps_by_vendor`).
2. **Against contract and target.** Compare each vendor with its contract terms
   (`vendor-*` nodes) and with the `outsourced` row in `TARGETS.md`.
3. **Structural or new?** Compare each vendor's month with its own trailing three months.
   `partner_b`'s five-point FCR gap is structural; a new drop on top of it is a separate
   finding.
4. **Localise any new move** by channel and topic. A move confined to one channel at one
   vendor (as in August 2025) points to staffing or training at that site.
5. **Mix check** (`simpsons-paradox-guard`): confirm vendors had comparable topic mixes.
6. **Write up** per `output-format-spec`, one SIGNAL line per vendor per metric.

## Output

A table of vendor by metric with ITT status, followed by findings in order of size.

## Pitfalls

- Reporting `partner_a` NPS monthly: about 180 responses, too noisy. Use the quarter.
- Explaining `partner_b`'s whole gap with the August incident.
- Comparing vendors on AHT without checking channel mix.
