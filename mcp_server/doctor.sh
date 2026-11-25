#!/usr/bin/env bash
# Diagnose the optional Neo4j backend and print the fix for each failure.
#
#   mcp_server/doctor.sh
#
# Checks, in order: python + neo4j driver, NEO4J_* settings, the bolt port, authentication
# and node count, and whether the graph is behind the markdown KG. Reads ./.env if present.
# The markdown backend needs none of this.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$ROOT/.env"
  set +a
fi

PY="${SPA_PYTHON:-}"
[ -z "$PY" ] && [ -x "$ROOT/.venv/bin/python" ] && PY="$ROOT/.venv/bin/python"
[ -z "$PY" ] && PY="$(command -v python3 || true)"

pass() { printf '  ok    %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; STATUS=1; }
fix()  { printf '        fix: %s\n' "$*"; }
STATUS=0

echo "Neo4j backend doctor"

if [ -z "$PY" ]; then
  fail "no python found"; fix "run scripts/setup.sh"; exit 1
fi
pass "python: $PY"

if "$PY" -c "import neo4j" 2>/dev/null; then
  pass "neo4j driver installed"
else
  fail "neo4j driver missing"; fix "$PY -m pip install neo4j"; exit 1
fi

missing=""
for v in NEO4J_URI NEO4J_USER NEO4J_PASSWORD; do
  [ -z "${!v:-}" ] && missing="$missing $v"
done
if [ -n "$missing" ]; then
  fail "not set:$missing"; fix "copy .env.example to .env and fill in the NEO4J_* values"; exit 1
fi
pass "NEO4J_URI=$NEO4J_URI (user $NEO4J_USER)"

HOSTPORT="$(printf '%s' "$NEO4J_URI" | sed -E 's|^[a-z+]+://||; s|/.*$||')"
HOST="${HOSTPORT%%:*}"
PORT="${HOSTPORT##*:}"
[ "$PORT" = "$HOSTPORT" ] && PORT=7687
if "$PY" - "$HOST" "$PORT" <<'EOF'
import socket, sys
s = socket.socket(); s.settimeout(3)
sys.exit(0 if s.connect_ex((sys.argv[1], int(sys.argv[2]))) == 0 else 1)
EOF
then
  pass "port $PORT on $HOST is accepting connections"
else
  fail "nothing listening on $HOST:$PORT"
  fix "start Neo4j 5.x (container or local install), then re-run this script"
  exit 1
fi

if ! OUT="$("$PY" mcp_server/migrate_kg.py --status 2>&1)"; then
  fail "could not query Neo4j: $(printf '%s' "$OUT" | tail -n 1)"
  fix "check NEO4J_USER / NEO4J_PASSWORD in .env"
  exit 1
fi
pass "authenticated; status: $OUT"

case "$OUT" in
  *'"node_count": null'*|*'"node_count": 0'*)
    fail "graph is empty"; fix "$PY mcp_server/migrate_kg.py --clean" ;;
  *'"freshness": "stale"'*|*'"freshness": "unknown"'*)
    fail "graph is behind the markdown KG"; fix "scripts/sync_kg.sh --force" ;;
  *) pass "graph is current" ;;
esac

exit "$STATUS"
