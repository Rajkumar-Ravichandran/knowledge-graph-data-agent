---
name: pr-review
description: Background reviewer for open pull requests on this repository - deterministic checks first (KG validation, tests, sensitive-content scan, conflict check), then one model review, posted back as a PR comment. Runs on a schedule; only touches PRs that carry the review label. Use for "how does the PR review sweep work", "schedule the PR reviewer", "set up the review bot". For an on-demand run in the current session use pr-review-invoke.
---

# pr-review

## When to use

Scheduled (cron or CI schedule) review of pull requests that change the knowledge graph,
skills or library. A person asks for an immediate run through `pr-review-invoke` or the
`/spa-pr-review-sweep` command.

## Gates

1. **Label-gated.** Only PRs with the review label (default `agent-review`, configurable)
   are processed. Every other PR is left untouched, including drafts unless the label says
   otherwise.
2. **Deterministic first.** If a deterministic check fails, the comment reports that failure
   and the model review is skipped; there is no point reviewing prose on a branch that does
   not validate.
3. **Comment only.** The sweep comments. It never approves, merges, pushes, closes or
   relabels beyond its own "reviewed at <commit>" marker.
4. **Idempotent.** A PR already reviewed at its current head commit is skipped.
5. **Dry run by default.** Without `--post` the sweep prints the comments it would write.
   A scheduler enables `--post` only after a maintainer has confirmed the dry-run output once
   for the repository; an interactive run needs the user to confirm each time.

## Steps per PR

1. List open labelled PRs with the GitHub CLI (`gh pr list --label agent-review`).
2. Check out the head in a temporary worktree.
3. Run, in order, and collect results:

   ```bash
   spa kg validate --strict
   spa scan
   python -m pytest -q
   python scripts/check_plugin_parity.py
   ```

4. Classify the change (KG content, skill text, library code, mixed) from the diff paths.
5. If all deterministic checks pass, run one model review against the classification's
   checklist: KG edits follow `knowledge_graph/SCHEMA.md` and cite a source; skill edits keep
   gates intact; code edits keep the executor read-only and the contract enforced.
6. Post one comment with a pass/fail table and the review, or print it in dry run.

The sweep is implemented in `scripts/pr_review_sweep.py`:

```bash
python scripts/pr_review_sweep.py                 # dry run
python scripts/pr_review_sweep.py --post          # post comments
python scripts/pr_review_sweep.py --pr 42         # one PR
```

Run `python scripts/pr_review_sweep.py --help` for the exact flags.

## Output

Per PR: number, head commit, each check with pass/fail, the classification, the review
findings ordered by severity, and whether the comment was posted or only printed.
