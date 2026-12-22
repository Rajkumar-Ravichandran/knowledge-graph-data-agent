---
id: program-fcr-uplift-measurement
title: Measuring the FCR uplift program (intent-to-treat)
type: analytical
last_verified: 2026-11-24
related: [program-fcr-uplift-charter, program-impact-evaluation, significance-policy, acronym-collisions, simpsons-paradox-guard]
---

## Rule

Report the program's effect as an intent-to-treat estimate: compare every pilot group with
every control group, by assignment, regardless of whether agents actually used the new
articles. Per-protocol numbers (users only) may be shown second, labelled as such.

## Why

Agents who adopt new material early are usually the stronger agents. Comparing users with
non-users credits the program with their pre-existing skill.

## How to apply

1. Unit: team-by-vendor group (nine in the demo roster). Outcome: weekly FCR on `bug` and
   `cancel` contacts only; blended FCR is secondary.
2. Estimate: difference-in-differences of pilot minus control, Q1 FY2026 against the
   eight weeks before launch. With nine groups, use a permutation test over assignments
   rather than a z-test.
3. Guardrails: transfer rate must not rise; cancel FCR is read together with a retention
   measure when one exists; exclude the week of any vendor incident from both arms.
4. Wording: "intent-to-treat effect" in full on first use. The abbreviation ITT is reserved
   for intention to target in scorecards (`acronym-collisions`).

## Source

- `src-program-office` — FCR uplift program scope, rollout plan and success criteria.
