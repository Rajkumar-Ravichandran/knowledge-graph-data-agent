---
name: pr-review-invoke
description: Run the PR review sweep now. Use "/spa-pr-review-sweep" or "review the open PRs now". Label-gated; comments need approval.
metadata:
  author: Rajkumar-Ravichandran
  tags:
    - pull-requests
    - review-sweep
    - automation
---

# pr-review-invoke

## When to use

A person wants the `pr-review` sweep immediately. Explicit invocation only; never start it
on your own.

## Gates

1. All `pr-review` gates apply (label-gated, deterministic checks first, comment only,
   idempotent).
2. **Dry run first.** Run without `--post`, show the comments that would be written, and post
   only after the user confirms in this turn.
3. **GitHub CLI authenticated.** Check `gh auth status`; if it fails, stop and tell the user to
   log in. Never ask for or handle a token yourself.

## Steps

1. Parse the arguments: an optional PR number, optional `--post` intent.
2. Dry run:

   ```bash
   python scripts/pr_review_sweep.py --pr 42
   ```

   or, for every labelled PR, without `--pr`.
3. Show the per-PR results and the comment text.
4. If the user confirms, rerun with `--post`.

## Output

The sweep's per-PR summary, then "dry run, nothing posted" or the list of PRs commented on.
