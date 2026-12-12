---
name: pr-review-invoke
description: Run the PR review sweep right now in this session instead of waiting for the schedule, optionally for a single PR. Use for "/spa-pr-review-sweep", "review the open PRs now", "run the PR sweep on PR 42", "re-review my PR". Same gates as pr-review - label-gated, comment-only, dry run unless the user confirms posting.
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
