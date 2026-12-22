---
id: rate-mix-method
title: Rate/mix decomposition method
type: analytical
last_verified: 2026-11-24
related: [rca-rate-mix, rate_mix_inputs, monthly_aht_by_channel, simpsons-paradox-guard, aht-mix-shift-2025]
---

## Rule

When a blended rate moves, split the change into a **rate effect** (the slices themselves
changed) and a **mix effect** (volume moved between slices with different levels) before
attributing it to anyone.

## Why

Blended AHT fell from about 8.54 minutes in H1 2025 to 8.36 in H2 while phone, chat and
email AHT each stayed flat to within 0.05 minutes. Every bit of the 0.18-minute drop is mix:
chat (7.4 minutes) took share from phone (10.6). Calling that a productivity gain would be
wrong.

## How to apply

For slices *i* with baseline share w0 and rate r0, current share w1 and rate r1, and blended
rates R0 and R1:

- rate effect of slice i = (r1 - r0) x (w0 + w1) / 2
- mix effect of slice i = (w1 - w0) x ((r0 + r1) / 2 - (R0 + R1) / 2)
- summed over slices, the two add up exactly to the change in the blended rate (midpoint
  weights, no residual). Centring the mix term on the blended rate means moving volume into
  an average slice contributes nothing, so each slice's row reads on its own.

`spa.analytics.rate_mix.decompose` implements this; `rate_mix_inputs` returns its inputs.
Decompose over one dimension at a time, starting with the dimension most likely to have
shifted (channel for AHT, topic for FCR), then cross the top two. Report both effects in
metric units and as a share of the change. A mix share of 60% or more means "mix-driven".
