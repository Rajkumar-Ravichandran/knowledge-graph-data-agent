# Acme Support targets (FY2025 and FY2026)

The single source for scorecard targets. Fictional numbers for the demo domain, set so that
FY2025 actuals in the demo warehouse land a mix of green, amber and red. The fiscal year is
the calendar year (`operating-calendar`). Source: `src-targets-plan` in `SOURCES.md`.

- How to score against these: `itt-method` (intention to target, ITT).
- `spa.analytics.business_review` parses the ITT band table and the two monthly tables
  below. It keys targets by metric id and month, so keep the first column named `metric` and
  the month headers as `YYYY-MM`.
- `tests/test_kg_content.py` checks every table here against the metric nodes: ids exist,
  directions match, values sit inside each metric's `valid_range`, and annual targets agree
  with their monthly glide paths.
- Rates are written as percentages (72.0% means 0.72 in the metric's own units). AHT is in
  minutes, NPS in points, volume in contacts.

## ITT bands

| band | min ITT | color | meaning |
|---|---|---|---|
| on_track | 100 | green | At or better than target. |
| at_risk | 95 | amber | Short of target by less than 5% of it. |
| off_track | < 95 | red | Short of target by 5% or more. |

Volume has no ITT. It is flagged when it is more than 10% away from plan in either direction.

## ITT direction by metric

| scorecard metric | direction | ITT formula | target type |
|---|---|---|---|
| fcr_rate | higher_better | 100 x actual / target | target |
| transfer_rate | lower_better | 100 x target / actual | target |
| aht_minutes | lower_better | 100 x target / actual | target |
| csat_rate | higher_better | 100 x actual / target | target |
| nps | higher_better | 100 + (actual - target) | target |
| contact_volume | neutral | none; variance to plan in % | plan |
| customer_reach | neutral | none; descriptive count | none |

## Annual targets by segment

`all` is every non-test contact. Segment rows use the segment nodes of the same id. Volume
for `enterprise` plus `self_serve` equals `all`; `outsourced` is a cut by vendor and overlaps
both.

| segment | scorecard metric | FY2025 | FY2026 |
|---|---|---|---|
| all | fcr_rate | 72.0% | 74.0% |
| all | transfer_rate | 17.0% | 16.0% |
| all | aht_minutes | 8.6 | 8.3 |
| all | csat_rate | 72.0% | 74.0% |
| all | nps | -8 | -5 |
| all | contact_volume | 78,000 | 80,000 |
| enterprise | fcr_rate | 73.0% | 75.0% |
| enterprise | transfer_rate | 16.5% | 15.5% |
| enterprise | aht_minutes | 8.6 | 8.3 |
| enterprise | csat_rate | 72.0% | 74.0% |
| enterprise | nps | -8 | -5 |
| enterprise | contact_volume | 7,800 | 8,000 |
| self_serve | fcr_rate | 72.0% | 74.0% |
| self_serve | transfer_rate | 17.0% | 16.0% |
| self_serve | aht_minutes | 8.6 | 8.3 |
| self_serve | csat_rate | 72.0% | 74.0% |
| self_serve | nps | -8 | -5 |
| self_serve | contact_volume | 70,200 | 72,000 |
| outsourced | fcr_rate | 70.0% | 72.0% |
| outsourced | transfer_rate | 18.0% | 17.0% |
| outsourced | aht_minutes | 8.6 | 8.3 |
| outsourced | csat_rate | 70.0% | 72.0% |
| outsourced | nps | -10 | -7 |
| outsourced | contact_volume | 37,000 | 38,000 |

The FY2026 FCR target assumes the FCR uplift program delivers about two points
(`program-fcr-uplift-charter`).

## FY2025 monthly targets (all customers)

Glide paths step towards the annual target. For rates, the mean of the twelve months equals
the annual target; for volume, the months sum to the annual plan.

| metric | 2025-01 | 2025-02 | 2025-03 | 2025-04 | 2025-05 | 2025-06 | 2025-07 | 2025-08 | 2025-09 | 2025-10 | 2025-11 | 2025-12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fcr_rate | 71.0% | 71.0% | 71.0% | 71.5% | 71.5% | 72.0% | 72.0% | 72.0% | 72.5% | 72.5% | 73.0% | 73.0% |
| transfer_rate | 17.5% | 17.5% | 17.5% | 17.0% | 17.0% | 17.0% | 17.0% | 17.0% | 17.0% | 16.5% | 16.5% | 16.5% |
| aht_minutes | 8.8 | 8.8 | 8.8 | 8.6 | 8.6 | 8.6 | 8.6 | 8.6 | 8.6 | 8.4 | 8.4 | 8.4 |
| csat_rate | 71.5% | 71.5% | 71.5% | 72.0% | 72.0% | 72.0% | 72.0% | 72.0% | 72.0% | 72.5% | 72.5% | 72.5% |
| nps | -9 | -9 | -9 | -8 | -8 | -8 | -8 | -8 | -8 | -7 | -7 | -7 |
| contact_volume | 6,800 | 6,200 | 7,000 | 6,900 | 6,900 | 6,500 | 6,500 | 6,200 | 6,000 | 6,200 | 5,800 | 7,000 |

## FY2026 monthly targets (all customers)

| metric | 2026-01 | 2026-02 | 2026-03 | 2026-04 | 2026-05 | 2026-06 | 2026-07 | 2026-08 | 2026-09 | 2026-10 | 2026-11 | 2026-12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fcr_rate | 72.5% | 72.5% | 73.0% | 73.0% | 73.5% | 74.0% | 74.0% | 74.5% | 74.5% | 75.0% | 75.0% | 75.5% |
| transfer_rate | 16.5% | 16.5% | 16.5% | 16.0% | 16.0% | 16.0% | 16.0% | 16.0% | 16.0% | 15.5% | 15.5% | 15.5% |
| aht_minutes | 8.5 | 8.5 | 8.5 | 8.3 | 8.3 | 8.3 | 8.3 | 8.3 | 8.3 | 8.1 | 8.1 | 8.1 |
| csat_rate | 73.5% | 73.5% | 73.5% | 74.0% | 74.0% | 74.0% | 74.0% | 74.0% | 74.0% | 74.5% | 74.5% | 74.5% |
| nps | -6 | -6 | -6 | -5 | -5 | -5 | -5 | -5 | -5 | -4 | -4 | -4 |
| contact_volume | 7,000 | 6,400 | 7,200 | 7,100 | 7,100 | 6,700 | 6,700 | 6,300 | 6,100 | 6,300 | 5,900 | 7,200 |

## FY2025 result (for orientation)

| scorecard metric | FY2025 actual | FY2025 target | ITT | status |
|---|---|---|---|---|
| fcr_rate | 70.6% | 72.0% | 98.1 | amber |
| transfer_rate | 18.2% | 17.0% | 93.6 | red |
| aht_minutes | 8.46 | 8.6 | 101.7 | green |
| csat_rate | 70.1% | 72.0% | 97.4 | amber |
| nps | -10.5 | -8 | 97.5 | amber |
| contact_volume | 77,310 | 78,000 | n/a (-0.9% to plan) | within plan |

Actuals: non-test contacts dated in 2025; survey metrics on responses dated in 2025.
