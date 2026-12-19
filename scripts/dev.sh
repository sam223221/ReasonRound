#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -x .venv/bin/uvicorn || ! -d frontend/node_modules ]]; then
  echo 'Run scripts/setup.sh first.'
  exit 1
fi
.venv/bin/uvicorn backend.app:app --host 127.0.0.1 --port 8000 --ws-max-size 1048576 &
league_api_pid=$!
cleanup() { kill "$league_api_pid" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
npm --prefix frontend run dev
