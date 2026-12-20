#!/usr/bin/env bash
# One-command local setup: virtualenv, install, demo data, KG check, git hooks, doctor.
#
#   scripts/setup.sh                       # core + dev tools
#   scripts/setup.sh --extras mcp,graph    # plus optional extras (comma-separated)
#   scripts/setup.sh --no-data --no-hooks
#
# Re-run safe. Uses Python 3.13–3.15 found on PATH (override with PYTHON=/path/to/python).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VENV="$ROOT/.venv"
EXTRAS=""
DATA=1
HOOKS=1

while [ $# -gt 0 ]; do
  case "$1" in
    --extras) EXTRAS="${2:-}"; shift 2 ;;
    --no-data) DATA=0; shift ;;
    --no-hooks) HOOKS=0; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

say()  { printf '\n==> %s\n' "$*"; }
die()  { printf 'error: %s\n' "$*" >&2; exit 1; }

find_python() {
  for py in "${PYTHON:-}" python3.15 python3.14 python3.13 python3; do
    [ -z "$py" ] && continue
    command -v "$py" >/dev/null 2>&1 || continue
    if "$py" -c 'import sys; sys.exit(0 if (3, 13) <= sys.version_info[:2] < (3, 16) else 1)'; then
      echo "$py"; return 0
    fi
  done
  return 1
}

PY_SYS="$(find_python)" || die "need Python 3.13–3.15 on PATH (or set PYTHON=...)"
say "Using $("$PY_SYS" --version) ($PY_SYS)"

target_version="$($PY_SYS -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
current_version=""
if [ -x "$VENV/bin/python" ]; then
  current_version="$($VENV/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
fi

if [ "$current_version" != "$target_version" ] && [ -x "$VENV/bin/python" ]; then
  say "Replacing .venv Python $current_version with Python $target_version"
  "$PY_SYS" -m venv --clear "$VENV"
elif [ ! -x "$VENV/bin/python" ]; then
  say "Creating virtualenv at .venv"
  "$PY_SYS" -m venv "$VENV"
fi
PY="$VENV/bin/python"

say "Installing the package (editable) with dev tools"
"$PY" -m pip install -q --upgrade pip
"$PY" -m pip install -q -e ".[dev]"

if [ -n "$EXTRAS" ]; then
  say "Installing extras: $EXTRAS"
  IFS=',' read -r -a list <<< "$EXTRAS"
  for extra in "${list[@]}"; do
    "$PY" -m pip install -q -e ".[$extra]" || echo "  warning: extra '$extra' failed to install"
  done
fi

if [ "$DATA" = 1 ]; then
  say "Generating the synthetic demo warehouse"
  "$PY" -m spa.cli data generate || echo "  warning: data generation failed; run 'spa data generate'"
fi

say "Validating the knowledge graph"
"$PY" -m spa.cli kg validate || echo "  warning: KG validation reported errors"

if [ "$HOOKS" = 1 ] && [ -d "$ROOT/.git" ]; then
  say "Installing git hooks"
  bash "$ROOT/scripts/git_hooks/install.sh"
fi

[ -f "$ROOT/.env" ] || { cp "$ROOT/.env.example" "$ROOT/.env"; say "Created .env from .env.example (edit as needed)"; }

say "Environment check"
"$PY" -m spa.doctor || true

say "Done. Activate with: source .venv/bin/activate"
