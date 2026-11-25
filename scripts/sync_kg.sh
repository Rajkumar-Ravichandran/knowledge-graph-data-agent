#!/usr/bin/env bash
# Keep the optional Neo4j copy of the knowledge graph in step with the markdown files.
#
# Modes (first argument):
#   (none)     migrate again when markdown has changed since the last migration
#   --check    compare only; exit status 1 means the graph is behind
#   --force    migrate whatever the freshness says
#
# Missing configuration, a missing driver or an unreachable server is reported on stderr and
# treated as success (exit 0), so a session-start hook can call this without failing the
# session. --check is the one mode that can return non-zero.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 0
MODE="${1:-}"

if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$ROOT/.env"
  set +a
fi

PY="${SPA_PYTHON:-}"
[ -z "$PY" ] && [ -x "$ROOT/.venv/bin/python" ] && PY="$ROOT/.venv/bin/python"
[ -z "$PY" ] && PY="$(command -v python3 || true)"

note() { echo "sync_kg: $*" >&2; }

if [ -z "$PY" ]; then note "no python; skipping"; exit 0; fi
if [ -z "${NEO4J_URI:-}" ]; then note "NEO4J_URI not set; markdown backend only, nothing to sync"; exit 0; fi
if ! "$PY" -c "import neo4j" 2>/dev/null; then note "neo4j driver not installed; skipping"; exit 0; fi

if [ "$MODE" != "--force" ]; then
  if ! STATUS="$("$PY" mcp_server/migrate_kg.py --status 2>/dev/null)"; then
    note "Neo4j unreachable; skipping"
    [ "$MODE" = "--check" ] && exit 1
    exit 0
  fi
  case "$STATUS" in
    *'"freshness": "fresh"'*)
      note "graph is current"
      exit 0 ;;
  esac
  note "graph is stale ($STATUS)"
  [ "$MODE" = "--check" ] && exit 1
fi

if "$PY" mcp_server/migrate_kg.py --clean >/dev/null 2>&1; then
  note "graph rebuilt"
else
  note "rebuild failed; run mcp_server/doctor.sh"
fi
exit 0
