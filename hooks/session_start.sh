#!/usr/bin/env bash
# SessionStart hook: create a per-session scratch directory, announce it, and inject the
# routing core as added context. Reads the hook event JSON on stdin (optional).
set -euo pipefail

spa_home="${SPA_HOME:-$HOME/.spa}"

event="$(cat 2>/dev/null || true)"
session_id=""
if [ -n "$event" ] && command -v python3 >/dev/null 2>&1; then
  session_id="$(printf '%s' "$event" | python3 -c 'import json,sys
try:
    print(json.load(sys.stdin).get("session_id") or "")
except Exception:
    print("")' 2>/dev/null || true)"
fi
session_id="$(printf '%s' "$session_id" | tr -cd 'A-Za-z0-9_-' | cut -c1-64)"
if [ -z "$session_id" ]; then
  session_id="session-$(date +%Y%m%d-%H%M%S)-$$"
fi

scratch="$spa_home/scratch/$session_id"
mkdir -p "$scratch/sections" "$scratch/sql" "$spa_home/output"

if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  printf 'export SPA_SCRATCH=%q\n' "$scratch" >> "$CLAUDE_ENV_FILE"
fi

announcement="$(cat <<EOF
Service Performance Data Agent session started.
Session scratch directory: $scratch
Final deliverables go to: $spa_home/output
Set SPA_SCRATCH to the scratch directory if it is not already exported:
  export SPA_SCRATCH="$scratch"
Before any SQL, run the kg-resolver skill and write kg_resolution.md to the scratch directory. See AGENTS.md.
EOF
)"

# The routing core (generated from AGENTS.md by scripts/build_routing_core.py) sits next to
# this script both in the plugin bundle and in the source repository.
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
routing_core=""
for candidate in "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/hooks/routing-core.md}" \
                 "$script_dir/routing-core.md"; do
  if [ -n "$candidate" ] && [ -f "$candidate" ]; then
    routing_core="$candidate"
    break
  fi
done

if [ -n "$routing_core" ]; then
  context="$announcement"$'\n\n'"$(cat "$routing_core")"
else
  context="$announcement"$'\n'"Routing core not found next to this hook; read AGENTS.md before any data task."
fi

# Claude Code reads SessionStart context from hookSpecificOutput.additionalContext.
# Without python3 to encode JSON, plain stdout is still added to the context.
if command -v python3 >/dev/null 2>&1; then
  printf '%s' "$context" | python3 -c 'import json, sys
print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                         "additionalContext": sys.stdin.read()}}))'
else
  printf '%s\n' "$context"
fi
