#!/usr/bin/env bash
# Prepare the voice-of-customer (VOC) demo: make sure the demo warehouse exists, write the
# synthetic transcripts table into it, and run the VOC health check.
#
# Usage: scripts/voc_setup.sh [--db PATH] [--embeddings] [--python PATH]
#   --db PATH       DuckDB file (default: $SPA_DEMO_DB or ~/.spa/demo/acme.duckdb)
#   --embeddings    also install sentence-transformers for the embedding backend
#   --python PATH   interpreter to use (default: .venv/bin/python if present, else python3)
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB="${SPA_DEMO_DB:-${SPA_HOME:-$HOME/.spa}/demo/acme.duckdb}"
EMBEDDINGS=0
if [[ -x "$REPO/.venv/bin/python" ]]; then PY="$REPO/.venv/bin/python"; else PY="python3"; fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --db) DB="$2"; shift 2 ;;
    --embeddings) EMBEDDINGS=1; shift ;;
    --python) PY="$2"; shift 2 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

export PYTHONPATH="$REPO/src${PYTHONPATH:+:$PYTHONPATH}"
export SPA_DEMO_DB="$DB"

if [[ ! -f "$DB" ]]; then
  echo "demo warehouse not found at $DB; generating it"
  "$PY" -c "import sys; from spa.data.generate import write_warehouse; print(write_warehouse(sys.argv[1]))" "$DB"
fi

if [[ "$EMBEDDINGS" -eq 1 ]]; then
  echo "installing sentence-transformers (embedding backend)"
  "$PY" -m pip install --quiet sentence-transformers
fi

"$PY" -m spa.data.transcripts --db "$DB"

BACKEND=tfidf
[[ "$EMBEDDINGS" -eq 1 ]] && BACKEND=embedding
"$PY" "$REPO/scripts/voc_query.py" --db "$DB" --backend "$BACKEND" --health-check
