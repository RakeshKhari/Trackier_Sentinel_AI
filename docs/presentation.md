# Trackier Sentinel AI — Hackathon presentation

## Problem
When tracking breaks, QA, support and account managers manually stitch together clicks, advertiser postbacks,
conversions, publisher postbacks and reports to answer: *Why is this conversion missing? Who is affected? Is it our
platform, the advertiser's integration, or configuration?* The evidence lives in different tables and logs; the
analysis is slow and depends on individual expertise.

## Solution
An AI investigation layer that:
1. Correlates every step of the attribution lifecycle with deterministic, testable code.
2. Validates postback configurations against a configurable macro registry.
3. Detects campaign and traffic anomalies against each campaign's own baseline, with significance tests.
4. Reconciles advertiser vs platform conversions with an exact, evidence-backed discrepancy breakdown.
5. Uses Claude to explain the evidence: confirmed facts vs hypotheses, alternatives, missing evidence, next actions.
6. Keeps an audited history of every investigation.

## Architecture & AI agent workflow
Intent Classifier → Data Retrieval (tenant-scoped functions only) → Attribution / Postback / Analytics agents
(deterministic) → Root Cause agent (Claude, structured output, fabrication guard) → Response agent → persisted
investigation. See `docs/architecture.md`.

## Innovation
- **Facts are computed, explanations are generated.** Claude never calculates totals or matches records.
- **Fabrication guard:** Claude answers referencing IDs absent from the evidence are rejected and retried.
- **Cross-module reasoning:** e.g. "PUB001 isn't receiving postbacks" is traced *upstream* to advertiser postbacks
  that lost the click ID — publisher delivery itself is healthy.
- **Graded traffic classification** that never labels a publisher fraudulent on one signal.
- **QA Release Guardian** connects test automation to tracking intelligence with deterministic failure triage.

## Technology
Python · FastAPI · Pydantic · SQLAlchemy · pandas · Anthropic Python SDK (Claude) · SQLite (PostgreSQL-ready) ·
React · TypeScript · Vite · Tailwind · Recharts · Lucide · Pytest · Playwright · Allure · Vitest.

## Business value (qualitative — no invented metrics)
- Faster, consistent first-line diagnosis of attribution issues.
- Earlier detection of integration breakages (e.g. click ID mapping) before they become reconciliation disputes.
- Shared, auditable evidence for advertisers, publishers and finance.

## 4-minute live demo
The full timed script, talk track, guardrails and recovery plan are in **[demo_script.md](demo_script.md)**. In the app,
the **Demo guide** button (header) opens the same steps as one-click deep links. `scripts/demo_check.py` verifies all
31 claims and scenarios before you present.

## Roadmap
- Read-only connectors to real tracking data (behind the repository interface) and authorized staging QA.
- Streaming ingestion and scheduled anomaly scans with notifications.
- Alembic migrations, PostgreSQL, Redis rate limiting, SSO, httpOnly-cookie sessions.
- Claude-assisted test generation from approved templates with human review.
