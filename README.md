# Trackier Sentinel AI

**Every Click. Every Conversion. Every Anomaly. Under AI Intelligence.**

An AI-native investigation layer for affiliate tracking: it correlates clicks, advertiser postbacks, conversions and
publisher postbacks with **deterministic Python engines**, and uses **Anthropic Claude** (the only LLM) to explain the
evidence — clearly separating confirmed facts from hypotheses.

> ⚠️ Hackathon MVP. **All data is synthetic.** No real Trackier APIs, schemas or macros are assumed; the integration
> layer is replaceable. Without an `ANTHROPIC_API_KEY` the app runs in a fully functional, clearly labelled **demo mode**.

## Modules

| Module | What it does |
|---|---|
| Overview | KPIs, business impact of open findings (measured vs estimate), clicks/conversions, CVR vs baseline, postback success, anomaly trend, severity distribution, alerts |
| AI Command Center | Natural-language questions → intent routing → investigation → root cause, with conversation history |
| Attribution Detective | 11-step lifecycle trace per click/transaction; click explorer with campaign/publisher/date/outcome filters |
| Postback Validator | Static validation against a configurable macro registry & integration profiles; masked secrets; corrected URL |
| Campaign Health | Per-campaign baselines, significance-gated anomalies, health score, trends, AI investigation |
| Traffic Intelligence | Spike / IP / geo / user-agent / click-to-conversion signals with graded, evidence-backed classification |
| Conversion Reconciliation | CSV upload (or samples), matching, exact discrepancy breakdown, findings, CSV report |
| QA Release Guardian | Runs allow-listed Pytest/Playwright/API suites, captures screenshots/logs, triages failures, Allure report |
| Investigation History | Searchable audit trail of every investigation |
| Settings | AI mode, security info, tenant thresholds (admin), audit log |

## Quick start (macOS/Linux, Python 3.11+, Node 20+)

```bash
./scripts/setup.sh          # venv, deps, Playwright Chromium, npm install, .env, seed
./scripts/start.sh          # backend :8000 + frontend :5173
```

Open **http://127.0.0.1:5173** → sign in (local demo credentials only):

| Role | Email | Password |
|---|---|---|
| Analyst | analyst@demo.sentinel | Analyst@123 |
| Admin | admin@demo.sentinel | Admin@123 |
| Viewer | viewer@demo.sentinel | Viewer@123 |
| Tenant B admin | admin@northwind.sentinel | Northwind@123 |

API docs: http://127.0.0.1:8000/docs

### Manual start
```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt && .venv/bin/playwright install chromium
cp .env.example .env
.venv/bin/python scripts/seed.py
(cd backend && ../.venv/bin/uvicorn app.main:app --port 8000)
(cd frontend && npm install && npx vite --port 5173)
```

## Real Trackier data (demo.trackier.io)

Sentinel can import a real Trackier network **read-only** (Admin API v2, GET allow-list) into its own tenant:
```bash
# .env: TRACKIER_API_KEY=<Global API Key>   (panel -> Automation -> API; whitelist this IP)
.venv/bin/python scripts/trackier_sync.py --check
.venv/bin/python scripts/trackier_sync.py --days 7 --admin-email you@company.com
```
See [docs/trackier_integration.md](docs/trackier_integration.md) for the verified endpoint mapping, safety model and what is reported as unknown.

## Presenting

```bash
.venv/bin/python scripts/demo_check.py   # verifies every demo claim + all 10 scenarios (must print READY TO PRESENT)
```
Then click **Demo guide** in the app header. See [docs/demo_script.md](docs/demo_script.md) for the 4-minute script.

## Enabling Claude

Set in `.env` (application runtime key — not your Claude Code login):
```
ANTHROPIC_API_KEY=sk-ant-...
CLAUDE_MODEL=claude-opus-5-5
AI_MODE=auto        # or 'claude' / 'demo'
```
Restart the backend. The header badge switches to "Claude mode" and each result shows `Claude · <model>` with token usage.
Claude is used for intent classification (guarded by deterministic entity extraction), root-cause explanations and QA
failure explanations. Calculations, matching, duplicates and reconciliation are always deterministic.

## Tests

```bash
./scripts/run_tests.sh      # backend pytest + frontend tsc/vitest + API & Playwright E2E (needs app running)
```
See `PROJECT_STATUS.md` for the latest recorded results.

## Docs

- [docs/setup_guide.md](docs/setup_guide.md) · [docs/architecture.md](docs/architecture.md) · [docs/api_documentation.md](docs/api_documentation.md)
- [docs/demo_scenarios.md](docs/demo_scenarios.md) — 10 deterministic injected scenarios
- [docs/snitch_integration.md](docs/snitch_integration.md) — send findings to Snitch, which phones the account owner
- [docs/security.md](docs/security.md) · [docs/presentation.md](docs/presentation.md) — 4-minute demo script & pitch

## Repository layout

```
backend/    FastAPI app (agents, engines, analytics, models, API) + pytest suite
frontend/   React + TypeScript + Vite + Tailwind + Recharts + Lucide (+ vitest)
automation/ Playwright/Pytest/API suites, page objects, Allure; QA Guardian artifacts
demo_data/  Synthetic CSV exports + reconciliation samples (regenerated by scripts/seed.py)
docs/       Architecture, API, scenarios, security, setup, presentation
scripts/    setup.sh, start.sh, run_tests.sh, seed.py
```
