# Architecture

```
                         ┌──────────────────────────────────────────────────────────────┐
  Browser (React/Vite)   │  FastAPI  /api/v1   (auth · RBAC · tenant scope · rate limit · audit)
  ──────────────────────►│                                                              │
  10 pages, Recharts     │  ┌───────────────── Agent pipeline (Orchestrator) ─────────┐ │
                         │  │ 1 Intent Classifier ── rules (+ Claude, guarded)        │ │
                         │  │ 2 Data Retrieval ───── tenant-scoped repository only    │ │
                         │  │ 3 Attribution agent ┐                                    │ │
                         │  │ 4 Postback agent    ├─ DETERMINISTIC engines (Python)    │ │
                         │  │ 5 Analytics agent   ┘   facts, checks, metrics, matching │ │
                         │  │ 6 Root Cause agent ─── Claude (structured, validated,    │ │
                         │  │                        fabrication guard) | demo rules   │ │
                         │  │ 7 Response agent ───── merge + Pydantic re-validation    │ │
                         │  └──────────────────────────────────────────────────────────┘ │
                         │  Reconciliation · QA Guardian (allow-listed pytest runner)    │
                         └───────────────┬───────────────────────────────┬──────────────┘
                                         │ SQLAlchemy                     │ Anthropic SDK (only LLM)
                                  SQLite (PostgreSQL-ready)        Claude API (optional)
```

## Key principles

1. **Deterministic first.** Every number, match, duplicate, discrepancy and anomaly is computed in Python
   (`services/attribution.py`, `analytics/*`, `services/reconciliation.py`, `services/postback_validator.py`).
2. **Claude interprets, never computes.** The Root Cause agent receives a sanitized evidence payload and returns
   hypotheses/alternatives/missing evidence/actions via `messages.parse` with a Pydantic schema. Confirmed facts are
   always replaced by the deterministic ones. Any identifier in Claude's output that is absent from the evidence
   triggers one corrective retry, then a labelled fallback to demo mode.
3. **No free-form data access.** Agents call `repositories/tracking.py` functions with the tenant ID from the token.
   No LLM-generated SQL, no tools, no shell.
4. **Honest labelling.** Each result carries `ai.source` (`demo`, `claude`, `claude_error_fallback_demo`) and
   `data_origin: synthetic`; the UI shows both.
5. **Replaceable integration layer.** No Trackier API contracts are assumed. To connect real data, implement the
   same repository interface (or load events into the same tables) — engines and UI stay unchanged.

## Backend layout (`backend/app`)

| Package | Responsibility |
|---|---|
| `core/` | config, signed-token auth + RBAC, rate limiter, secret masking, logging filter, tenant thresholds |
| `database/` | engine/session, deterministic seeder |
| `models/entities.py` | 18 tables (all required + `campaign_publishers` assignment) |
| `repositories/` | tenant-scoped read-only data access |
| `services/` | attribution engine, postback validator, reconciliation, reporting roll-up, dashboard, Claude service, investigations store, QA guardian, audit, playbook |
| `analytics/` | campaign health (baselines, Poisson/binomial significance), traffic signals (pandas) |
| `agents/` | 7 agents + prompts + orchestrator |
| `api/` | REST routers |

## Data model

`tenants, users, advertisers, publishers, campaigns, campaign_publishers, clicks, advertiser_postbacks, conversions,
publisher_postbacks, campaign_metrics, postback_profiles, investigations, investigation_evidence, anomalies,
reconciliation_runs, audit_logs, test_executions`.

- Every business table has `tenant_id`; composite unique keys are tenant-scoped (`(tenant_id, click_id)`, …).
- Money: `Numeric(14,4)` + Python `Decimal`. Timestamps: naive UTC, original event times preserved
  (`conversion_time` vs `received_at`/`created_at`).
- Transaction-ID uniqueness is a **business rule** (advertiser override → tenant default: advertiser|campaign|global|none),
  enforced by detection logic rather than a DB constraint, so duplicates are surfaced, not silently dropped.
- Duplicate clicks are never treated as duplicate conversions.
- Indexes on tenant + time / campaign / click / transaction columns.
- Schema created with `Base.metadata.create_all` (repeatable init); for production, add Alembic migrations.

## Investigation reasoning

1. Deterministic engines produce facts (checks, issues).
2. `CorrelationEngine` links records across tables (change points, blast radius, peers, outliers, timing) and marks which
   issues each correlation supports or contradicts.
3. Evidence strength = direct observation + corroboration − contradiction → confidence ceiling (`high`/`medium`/`low`);
   root causes that platform data cannot observe directly (e.g. CVR decline) are capped at `medium`.
4. Root Cause agent (Claude, or demo evidence rules) weighs competing hypotheses, citing only valid evidence references;
   output is validated and confidence is capped by the ceiling, with the cap disclosed.

## Campaign health method

Recent window (7d) vs the campaign's own baseline (21d). An anomaly requires both the configured relative threshold
**and** statistical significance (|z| ≥ 2.5: Poisson for counts, binomial for CVR/rejection rate) and a minimum sample.
Health score = 100 − severity penalties.

## Traffic classification

Signals: robust z-score click spike (median/MAD), /24 subnet concentration, geo concentration in a country rare for the
campaign, user-agent concentration/automation markers, sub-threshold click-to-conversion time. 0 signals → Normal,
1 → Unusual, 2 → Requires investigation, ≥3 → High-risk pattern. Never labelled "fraud".
