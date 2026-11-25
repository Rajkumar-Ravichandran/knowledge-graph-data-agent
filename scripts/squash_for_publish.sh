#!/usr/bin/env bash
# Rewrite history as a single root commit for a public push. Destructive: run only on a clone
# you are willing to discard if something goes wrong.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "error: working tree must be clean before squash (commit or stash first)." >&2
  exit 1
fi

if [[ -f PLAN.md || -f PARITY.md ]]; then
  echo "error: remove PLAN.md and PARITY.md before squash (see docs/PUBLISH.md)." >&2
  exit 1
fi

export GIT_AUTHOR_DATE="${GIT_AUTHOR_DATE:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"
export GIT_COMMITTER_DATE="$GIT_AUTHOR_DATE"

BRANCH="${1:-main}"
git checkout --orphan "_publish_squash"
git add -A
git commit -m "Initial public template release (0.1.0)

Sanitized Acme Support data agent template: knowledge graph, query contract,
skills, plugin bundle, eval harness, and offline demo warehouse."

git branch -M "$BRANCH"
echo "Squash complete on branch $BRANCH. Verify: make check && make publish-check"
echo "Then: git push -u origin $BRANCH  (force required if remote already exists)"