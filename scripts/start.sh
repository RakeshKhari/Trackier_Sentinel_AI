#!/usr/bin/env bash
# Start backend (port 8000) and frontend (port 5173). Ctrl+C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
(cd backend && ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000) &
BACK=$!
(cd frontend && npx vite --host 127.0.0.1 --port 5173) &
FRONT=$!
trap 'kill $BACK $FRONT 2>/dev/null' EXIT INT TERM
echo "Backend:  http://127.0.0.1:8000/docs"
echo "Frontend: http://127.0.0.1:5173  (login: analyst@demo.sentinel / Analyst@123)"
wait
