---
name: github-crawler
description: Import repository tables and SQL patterns as staged KG drafts. Use "crawl this repo" or "document upstream tables". Config and docs are recorded only. Human promotion is required.
metadata:
  author: Rajkumar-Ravichandran
  tags:
    - github
    - repository-research
    - source-control
---

# github-crawler

## When to use

- The user points at a repository (URL or local checkout) that builds tables the agent
  queries.
- An analysis references an upstream table or column with no node in
  `knowledge_graph/core/tables/`.

## Gates

1. **Staged only.** The crawler writes drafts to `knowledge_graph/_staged/` with a `staging:`
   block. It never writes live nodes. Promotion goes through `spa kg review` (see
   `contribute`).
2. **Read-only on the source.** Clone or read; never push, open issues or modify the crawled
   repository.
3. **Credentials from the environment.** Private repositories use the GitHub CLI's existing
   login or a token in the environment. Never put a token on the command line.
4. **Scan before staging.** Drafts pass `spa scan` before they are left in `_staged/`; remove
   anything the scan flags.
5. **Incremental.** The crawl manifest records file hashes; unchanged files are skipped.
6. **Local file links.** The selected root is resolved before crawling. Local crawls skip symbolic
   links inside that root and regular files with multiple hard links. This can also skip benign
   hard links inside the source tree. Local crawling fails closed if the platform does not support
   directory-relative opens and no-follow flags. GitHub crawling is not affected.

## Steps

1. Crawl:

   ```bash
   python scripts/crawl_github.py <owner>/<repo> --ref main
   python scripts/crawl_github.py ./path/to/local/checkout
   ```

   Run `python scripts/crawl_github.py --help` for the exact flags.
2. Review what was produced: `spa kg review list`.
3. Validate the drafts: `spa kg validate`.
4. Run `spa scan` over `knowledge_graph/_staged/`.
5. Summarise for the user which drafts are ready for review and which need a person to fill
   in meaning (for example column descriptions the code cannot reveal).

## Output

A table of drafts: node id, type, source file, and what still needs a human (missing
descriptions, guessed mandatory filters). Plus the command to review them.
