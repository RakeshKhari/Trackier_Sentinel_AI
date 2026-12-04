#!/usr/bin/env bash
# Runs every test layer. E2E/API automation requires ./scripts/start.sh running in another terminal.
set -uo pipefail
cd "$(dirname "$0")/.."
FAIL=0
echo "== Backend unit/integration tests (pytest) =="
(cd backend && ../.venv/bin/python -m pytest --alluredir=../automation/artifacts/backend-allure) || FAIL=1
echo "== Frontend type-check + unit tests (tsc + vitest) =="
(cd frontend && npx tsc -b --noEmit && npx vitest run) || FAIL=1
echo "== API + Playwright E2E journeys (requires running app) =="
if curl -sf http://127.0.0.1:8000/api/v1/health >/dev/null && curl -sf http://127.0.0.1:5173 >/dev/null; then
  (cd automation && PYTHONPATH=. ../.venv/bin/python -m pytest tests/api tests/e2e tests/staging --alluredir=artifacts/local/allure-results) || FAIL=1
  command -v allure >/dev/null && allure generate automation/artifacts/local/allure-results -o automation/artifacts/local/allure-report --clean >/dev/null && echo "Allure report: automation/artifacts/local/allure-report/index.html"
  echo "== Demo readiness (scripts/demo_check.py) =="
  .venv/bin/python scripts/demo_check.py | tail -1 || FAIL=1
else
  echo "SKIPPED: app not running (start it with ./scripts/start.sh)"; FAIL=1
fi
exit $FAIL
