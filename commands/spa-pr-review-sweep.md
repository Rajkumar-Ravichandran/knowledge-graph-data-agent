---
description: Run the PR review sweep now, optionally for one PR (dry run unless confirmed)
argument-hint: "[PR number]"
---

Run the pull request review sweep immediately using the `pr-review-invoke` skill.

- `$ARGUMENTS` may be a PR number. If it is empty, sweep every open PR carrying the review
  label.
- Start with a dry run, which prints the comments without posting:

  ```bash
  python scripts/pr_review_sweep.py --pr "$ARGUMENTS"
  ```

  (omit `--pr` when no number was given).
- Show the per-PR results and the comment text. Post with `--post` only after the user
  confirms in this conversation.

The sweep only comments. It never approves, merges, pushes or closes a PR.
