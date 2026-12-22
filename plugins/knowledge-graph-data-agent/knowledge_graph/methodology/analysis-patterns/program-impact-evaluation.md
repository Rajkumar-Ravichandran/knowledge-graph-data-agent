---
id: program-impact-evaluation
title: Evaluating a program, pilot or rollout
type: analysis-pattern
last_verified: 2026-11-24
related: [program-fcr-uplift-measurement, ai-assist-evaluation-design, proactive-success-playbook, significance-before-narrative, tiering]
analyzes: [fcr_rate, transfer_rate, aht_minutes, csat_rate]
---

## When to use

"Did X work?" for any intervention: a training program, a tool rollout, outreach. Tier 4.

## Steps

1. **Design brief before data.** Write down the unit (agent, team-by-vendor group, account),
   the assignment (random, staggered, self-selected), the outcome, the window and the
   guardrails. Get it agreed before running anything.
2. **Check the data exists.** Assignment and dates must be recorded. If not, stop and answer
   "not available", listing what is needed.
3. **Pick the estimator from the assignment:**
   - random assignment: difference in means by assigned group (intent-to-treat);
   - staggered rollout: difference-in-differences with group and week effects;
   - selected on a busy period (outreach lists): compare with eligible units that were not
     treated, never with the same units' own before period.
4. **Checks:** parallel pre-trends (at least eight weeks), stable mix inside groups, no
   incident overlapping the launch, a placebo date.
5. **Report** the effect with a confidence interval and the checks, then the narrative.

## Output

Effect, interval, method, assumptions, checks passed and failed, decision implication.

## Pitfalls

- Before/after on the whole organisation, which absorbs mix shifts and seasonality.
- Comparing users with non-users of a voluntary tool.
- Regression to the mean in outreach programs that pick accounts after a bad month.
