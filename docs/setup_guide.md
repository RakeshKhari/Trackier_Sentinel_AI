# Setup guide

## Prerequisites
- Python 3.11+ (developed on 3.13.1), Node.js 20+ (developed on 20.18), npm
- Optional: Allure CLI (`brew install allure`) for HTML reports
- Optional: an Anthropic API key for Claude mode

## Install
```bash
./scripts/setup.sh
```
This creates `.venv`, installs `backend/requirements.txt`, installs Playwright Chromium, runs `npm install` in
`frontend/`, copies `.env.example` → `.env` and seeds the database.

## Configure (`.env`)
| Variable | Default | Notes |
|---|---|---|
| `AI_MODE` | `auto` | `auto` = Claude when a key is present, else demo |
| `ANTHROPIC_API_KEY` | — | Runtime key for the app (never committed) |
| `CLAUDE_MODEL` | `claude-opus-5-5` | Any Claude model ID |
| `CLAUDE_EFFORT` | `medium` | `low`…`max` |
| `SECRET_KEY` | random per process | Set it so sessions survive restarts |
| `DATABASE_URL` | `sqlite:///backend/data/sentinel.db` | PostgreSQL URL works with an installed driver |
| `AUTO_SEED` | `true` | Seeds an empty DB on startup |
| `QA_BASE_URL` / `QA_API_BASE_URL` | local URLs | Targets for QA Guardian suites |
| `QA_STAGING_BASE_URL` | — | Only for an explicitly authorized staging environment |

## Run
```bash
./scripts/start.sh
```
- Frontend http://127.0.0.1:5173 (Vite proxies `/api` and `/qa-reports` to the backend)
- Backend http://127.0.0.1:8000 · Swagger http://127.0.0.1:8000/docs

## Reset demo data
```bash
.venv/bin/python scripts/seed.py
```

## Test
```bash
./scripts/run_tests.sh
# or individually
(cd backend && ../.venv/bin/python -m pytest)
(cd frontend && npx tsc -b --noEmit && npx vitest run)
(cd automation && PYTHONPATH=. ../.venv/bin/python -m pytest tests/api tests/e2e --alluredir=artifacts/local/allure-results)
```
QA suites can also be launched from the **QA Release Guardian** page (requires the frontend running for the UI suite).

## Troubleshooting
- **"Cannot reach the Sentinel API"** → backend not running on port 8000.
- **Logged out after backend restart** → set `SECRET_KEY` in `.env`.
- **429 on login during repeated test runs** → login is limited to 10/min per IP; wait a minute.
- **Playwright "Executable doesn't exist"** → `.venv/bin/playwright install chromium`.
