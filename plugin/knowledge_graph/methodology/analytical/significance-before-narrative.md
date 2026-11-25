---
id: significance-before-narrative
title: Test the move before explaining it
type: analytical
last_verified: 2026-11-24
related: [significance-policy, output-format-spec, rca-rate-mix, tiering]
---

## Rule

Establish that a change is real (statistically and in the data pipeline) before writing a
single sentence about why it happened. If it is not real, the deliverable says so and stops.

## Why

Once a story is written, people defend it. Week-to-week FCR at Acme moves by one to two
points from noise alone (about 1,300 contacts a week); a story about a 1.5-point move is
usually a story about noise. The `rca_noise` style case (two ordinary March weeks) must come
back "flat", not with a driver.

## How to apply

1. Run the test in `significance-policy` for the headline move. `spa rca` does this first
   and returns no drivers when the move is not significant.
2. Check the pipeline: open data incidents in the window, volume per day against normal,
   survey coverage for survey metrics (`survey_coverage_daily`).
3. Only then decompose and explain. The `## Answer` section of the deliverable leads with
   the test result ("FCR fell 4.5 points, p < 0.001") before the cause.
4. Not significant: "No meaningful change: the move is within normal week-to-week variation
   (p = 0.4)." No drivers, no speculation.
