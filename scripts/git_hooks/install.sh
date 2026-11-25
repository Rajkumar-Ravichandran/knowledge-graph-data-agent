#!/usr/bin/env bash
# Install this repo's git hooks (symlinks, so updates to the tracked scripts apply at once).
#
#   bash scripts/git_hooks/install.sh
#
# If you use the pre-commit framework instead, run `pre-commit install`; the two are
# alternatives, and this script will not overwrite a hook that is not one of ours.

set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
HOOKS_DIR="$(git rev-parse --git-path hooks)"
mkdir -p "$HOOKS_DIR"

for hook in pre-commit; do
  src="scripts/git_hooks/$hook"
  dst="$HOOKS_DIR/$hook"
  [ -f "$src" ] || { echo "skip $hook: $src missing"; continue; }
  chmod +x "$src"
  if [ -e "$dst" ] && [ ! -L "$dst" ]; then
    echo "skip $hook: $dst exists and is not a symlink (remove it to use ours)"
    continue
  fi
  ln -sf "$ROOT/$src" "$dst"
  echo "installed $dst -> $src"
done
