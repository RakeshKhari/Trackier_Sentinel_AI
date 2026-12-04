#!/usr/bin/env bash
# One-time local setup: Python venv + backend deps + Playwright browser + frontend deps.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/playwright install chromium
(cd frontend && npm install)
[ -f .env ] || cp .env.example .env
.venv/bin/python scripts/seed.py
echo "Setup complete. Run ./scripts/start.sh"
