# PROJECT_STATUS — Trackier Sentinel AI

_Last updated: 2026-12-04_

## Completed phases
1. ✅ Repository inspection — directory was empty; greenfield build on the recommended stack.
2. ✅ Data foundation — 18-table schema, tenant-scoped repository, deterministic seeder (seed 2, window 2026-11-01..30), CSV exports.
3. ✅ Core intelligence — Attribution engine (11-step lifecycle + campaign/publisher/duplicate/failed-postback scans), Postback validator, Campaign health, Traffic analyzer, Reconciliation.
4. ✅ Claude integration — `services/claude_service.py` (messages.parse + Pydantic, timeouts, retries, typed errors, refusal/truncation handling, server-side fallback w/ auto-retry without it, usage logging), 7 agents, fabrication guard, demo mode.
5. ✅ Frontend — 10 pages + login, React/TS/Vite/Tailwind/Recharts/Lucide.
6. ✅ Additional intelligence — traffic, investigation history, QA Release Guardian (allow-listed pytest runner, triage, screenshots, Allure).
7. ✅ Integration — all pages wired to APIs; verified in a real browser (no console errors).
8. ✅ Delivery — README, docs/, scripts, .env.example, demo script.

## Phase 9 (2026-12-04): independent QA audit + investigation-intelligence upgrade
- Independent backend and frontend audits reproduced 34 defects (several overlapping); all reproduced defects fixed with regression tests
  (`backend/tests/test_audit_regressions.py`, `backend/tests/test_intelligence.py`, `frontend/src/__tests__/regressions.test.tsx`).
- New deterministic correlation engine (`backend/app/services/correlation.py`): change points, blast radius, peer comparison,
  outlier tests, timing alignment, publisher breadth. Evidence-strength score caps every confidence level.
- Root Cause agent rewritten: competing hypotheses with rationale, supporting AND contradicting evidence, how-to-confirm,
  assumptions, prioritised next steps; Claude output rejected if it cites unknown IDs/references, restates the summary,
  or gives a single hypothesis for medium+ severity. Demo mode ranks hypotheses with evidence rules.
- Intent classifier: weighted multi-signal scoring with alternatives and clarification; LLM cannot override a clear rule match
  with low confidence; URLs masked before LLM/persistence.
- Attribution: conversion-before-click, attribution-window, multiple conversions per click, rejected retries, advertiser scope,
  transactions without click_id.
- Postback validator: swapped/case-mismatched/encoded macros, placeholder secrets, private hosts, credential/fragment masking,
  diff against the advertiser's observed live postbacks (per campaign).

## Phase 10 (2026-12-04): presentation quality + demo readiness
- Overview: business-impact panel computed from records (unattributed advertiser-reported conversions/amount, uncredited publisher
  payout, undelivered publisher notifications, duplicate exposure, revenue mismatch, high-risk traffic clicks) plus an explicitly
  labelled conversion-shortfall *estimate* (spike-driven declines excluded). `backend/app/services/impact.py`.
- Investigation timeline: plain-language break-point banner ("Broke at step N of 11", downstream consequences); flow chips show step ranges.
- Consistent severity/confidence semantics (hover definitions), skeleton loaders, actionable error hints, chart axis fixes,
  Command Center overflow + intent-line regression fixed, no horizontal scroll at 390px on any page.
- Demo: in-app Demo guide (8 timed steps, deep links that run each scenario), `docs/demo_script.md`, `scripts/demo_check.py`
  (31 checks of every quoted figure + all 10 scenarios), E2E `test_demo_flow.py` clicks through the guide.

## Phase 11 (2026-12-04): real Trackier data (demo.trackier.io) - read-only import
- Contract verified from Trackier's official OpenAPI spec (github.com/trackier/api-docs, Admin API v2) + help-center articles.
- `backend/app/integrations/trackier/client.py`: GET-only allow-list client, x-api-key, self-throttle 40/10s (documented 50/10s),
  retries, IP-whitelist/401 hints, key never logged. `importer.py`: advertisers, publishers, campaigns, clicks (pageToken),
  conversions, failed inbound postbacks (debug logs), publisher postbacks sent -> dedicated tenant; unknowns kept unknown.
- Per-tenant data source drives every label (badge, overview, investigations, reports): synthetic vs `trackier:<network>`.
- CLI `scripts/trackier_sync.py` (--check / import), admin API + Settings card, chat understands hex click IDs / numeric IDs.
- Tests: `backend/tests/test_trackier_import.py` (8, fake server following spec shapes) + 2 frontend tests.
- NOT YET RUN against demo.trackier.io: no TRACKIER_API_KEY in this environment; the claude.ai "Trackier Dev" connector's key is rejected.

## Current phase
Done (MVP). Remaining items are enhancements, listed below.

## Tests executed (latest run, 2026-12-04)
| Layer | Command | Result |
|---|---|---|
| Backend unit/integration | `cd backend && ../.venv/bin/python -m pytest` | **158 passed** |
| Frontend type-check | `npx tsc -b --noEmit` | clean |
| Frontend unit | `npx vitest run` | **26 passed** |
| Frontend production build | `npm run build` | success |
| API workflows | `automation/tests/api` | **10 passed** |
| Playwright E2E journeys 1–5 + observed-diff + navigation + demo flow | `automation/tests/e2e` | **8 passed** |
| Demo readiness | `scripts/demo_check.py` | **31/31 READY TO PRESENT** |
| Staging templates | `automation/tests/staging` | 11 skipped (no authorized staging — by design) |
| QA Guardian via product (ui_journeys) | POST `/api/v1/qa/run` | 6 passed, Allure report generated |
| QA Guardian triage demo | `failure_triage_demo` suite | 4 intentional failures classified network/configuration/test-data/application; 1 pass |

## Files created
`backend/app/**` (core, database, models, repositories, services, analytics, agents, api, schemas), `backend/tests/*` (7 files),
`frontend/src/**` (types, services, hooks, layouts, components, 10 pages + login, tests), `automation/**` (conftest, page objects,
api/e2e/staging/demo_failures suites), `scripts/{setup.sh,start.sh,run_tests.sh,seed.py}`, `docs/*.md`, `README.md`,
`.env.example`, `.gitignore`, `demo_data/*.csv`.

## Files modified
None outside this project (new repository).

## Key commands
```bash
./scripts/setup.sh && ./scripts/start.sh     # http://127.0.0.1:5173
./scripts/run_tests.sh
.venv/bin/python scripts/seed.py             # reset demo data
```

## Missing credentials
- `TRACKIER_API_KEY` for demo.trackier.io (+ IP whitelist in panel Automation -> API) - required for the real-data import.
- `ANTHROPIC_API_KEY` not configured → app runs in **demo mode**. Claude mode is implemented and unit-tested with an
  injected fake client (success, retry, fabrication-guard fallback, unavailability), but **has not been exercised
  against the live Anthropic API** in this environment.
- No Trackier API docs/credentials → no real integration (synthetic data only, by design).

## Known issues / limitations
- Claude mode still verified only with an injected fake client (no API key available).
- QA run lock is global across tenants (a concurrent run returns 409).
- Docker not installed on the build machine → no Dockerfile/compose shipped (would be unverified).
- Allure HTML served unauthenticated under random run IDs (see docs/security.md).
- Token in localStorage; in-process rate limiter & QA lock (single instance).
- Schema via `create_all` (no Alembic migrations yet).
- Login rate limit (10/min/IP) can throttle rapid repeated E2E runs; tests log in once per session to avoid it.

## Next exact action (if continuing)
1. Set `ANTHROPIC_API_KEY` in `.env`, restart backend, run "Investigate click ID CLK102" and confirm the `Claude · model` badge.
2. Add Alembic migrations + PostgreSQL profile; Dockerfiles once Docker is available.
