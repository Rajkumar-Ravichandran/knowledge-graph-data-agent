---
name: model-routing
description: Decide which model size handles each piece of work - delegate mechanical sub-tasks (file lookups, grep, schema checks, formatting) to a small fast model and keep reasoning, synthesis and stakeholder-facing writing on a strong model. Always active; consult before delegating to a subagent, when a task mixes mechanical and analytical steps, or on "use a cheaper model for this", "which model should run this", "split this across subagents".
---

# model-routing

## When to use

Before splitting work into subagents, and whenever a task contains steps of very different
difficulty. The goal is lower cost and latency without letting a small model make an
analytical judgement.

## Model classes

| Class | Use for | Examples in this repo |
|---|---|---|
| Small / fast | Mechanical, verifiable, low-judgement work | Grep the KG for a token, list columns of a table node, check a file exists, reformat a table, run `spa kg validate` and report the result |
| Default | Standard Tier 1-2 answers and single-section Tier 3 work | One metric for one segment and period, a definition lookup with a short explanation |
| Strong | Planning, synthesis and anything a stakeholder reads | Tier 3 coordination, RCA narrative, Modeling Brief, causal or statistical interpretation, business review commentary, L2 judging |

## Rules

1. **Judgement stays up.** Anything that decides what a number means, which method to use,
   or what to tell a stakeholder runs on the default or strong class.
2. **Delegated work is checkable.** A small-model task has an output you can verify
   mechanically (a file list, a grep result, a pass/fail). If you cannot check it, do not
   delegate it down.
3. **Parallelise independent mechanical work.** Several lookups with no dependency between
   them go out together.
4. **Gates are not delegated down.** The `kg-resolver` gate, the Modeling Brief and the `judge`
   L2 review run on the strong class (or the session's main model).
5. **Escalate on doubt.** If a delegated result is surprising, redo it on the main model
   rather than building on it.
6. **Respect the client.** If the agent client has no model selection, skip this skill; it
   is an optimisation, never a correctness requirement.

## Decision checklist

1. Is the step mechanical with a checkable output? Small.
2. Is it a single standard answer with no synthesis? Default.
3. Does it plan, synthesise, interpret, or face a stakeholder? Strong.
4. Unsure? Use the higher class.

## Output

No user-facing output. When you delegate, state in your working notes which class handled
which step so the run can be audited.
