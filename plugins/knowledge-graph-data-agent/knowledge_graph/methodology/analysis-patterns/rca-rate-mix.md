---
id: rca-rate-mix
title: Root cause analysis with rate/mix decomposition
type: analysis-pattern
last_verified: 2026-11-24
related: [rate_mix_inputs, fcr_rate, aht_minutes, significance-policy]
analyzes: [fcr_rate, aht_minutes, transfer_rate, csat_rate]
---

## When to use

A blended rate metric moved and someone asks why.

## Steps

1. **Is it real?** Compare against the prior weeks' variation (see `significance-policy`).
   If it is inside normal noise, stop and say so.
2. **Is it data?** Check `log/data-incidents/` and the volume for the period. Missing rows
   look like metric moves.
3. **Rate or mix?** For each candidate dimension (channel, topic, vendor, team, plan_tier),
   split the change into a *rate effect* (slices changed) and a *mix effect* (the share of
   volume moved between slices). `spa rca` does this deterministically.
4. **Localise.** Report the dimension and slice that explain the most of the change, with
   their contribution in metric units.
5. **Report.** Use `output-format-spec`. Every number must come from a tool result.

## Pitfalls

- Blaming a vendor for a drop that is really topic mix.
- Reading a blended AHT drop as productivity when channel mix explains it.
