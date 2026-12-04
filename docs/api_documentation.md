# API documentation

Interactive OpenAPI docs: **http://127.0.0.1:8000/docs** (Swagger UI) and `/openapi.json`.

## Conventions

- Base path `/api/v1`. JSON in/out except CSV upload (multipart) and CSV downloads.
- **Auth:** `POST /auth/login` returns a signed bearer token (HMAC-SHA256, TTL `TOKEN_TTL_MINUTES`). Send `Authorization: Bearer <token>`.
- **Roles:** `viewer` (read), `analyst` (+ run investigations, validations, uploads, QA runs), `admin` (+ thresholds, macro registry, audit log).
- **Tenancy:** the tenant is taken from the token, never from the request. Every query is tenant-scoped; cross-tenant IDs return `404`.
- **Pagination:** `page` (1-based) + `page_size`; responses are `{items, total, page, page_size}`.
- **Errors:** `{"detail": "..."}`. Validation errors return `422 {"detail": "Validation failed", "errors": [{field, message}]}` without echoing input values. Unhandled errors return `500 {"detail": "Internal server error", "request_id"}` — no stack traces.
- **Rate limits (per user/IP per minute):** default 240, AI/investigation endpoints 30, login 10 → `429` with `Retry-After`.
- Every response carries `X-Request-ID`.

## Endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health` | public | Liveness, DB status, effective AI mode |
| POST | `/auth/login` | public | Email/password → bearer token |
| GET | `/auth/me` | viewer | Current user + tenant |
| GET | `/dashboard/overview` | viewer | KPIs, daily series, CVR by campaign, severity distribution, alerts (also refreshes `anomalies`) |
| GET | `/ai/status` | viewer | Demo vs Claude mode, model |
| POST | `/ai/chat` | analyst | Natural-language investigation: `{message, campaign_id?, publisher_id?, click_id?, conversation_id?}` → `{conversation_id, intent, investigation}` |
| POST | `/attribution/investigate` | analyst | `{click_id | transaction_id | campaign_id/publisher_id}` → persisted investigation with root cause |
| GET | `/attribution/clicks` | viewer | Click explorer: `campaign_id, publisher_id, click_id, start, end, outcome, page, page_size` |
| GET | `/attribution/{click_id}` | viewer | Deterministic lifecycle only (no persistence, no LLM) |
| POST | `/postbacks/validate` | analyst | `{url, profile_id?, explain}` → validation (+ explained investigation) |
| GET | `/postbacks/failed` | viewer | Rejected advertiser + failed publisher postbacks |
| GET | `/postbacks/profiles` | viewer | Integration profiles / macro registry |
| POST | `/postbacks/profiles` | admin | Create profile |
| PUT | `/postbacks/profiles/{id}` | admin | Update profile |
| GET | `/campaigns` | viewer | Campaign list with health: `q, status, page, page_size` |
| GET | `/campaigns/{id}/health` | viewer | Totals, recent vs baseline, anomalies, daily series |
| POST | `/campaigns/{id}/investigate` | analyst | Health + missing-conversion evidence → explained investigation |
| POST | `/traffic/analyze` | analyst | `{campaign_id?, publisher_id?, start?, end?}` → traffic report + investigation |
| POST | `/reconciliation/run` | analyst | multipart `advertiser_file`, `platform_file` **or** `use_sample=true` |
| GET | `/reconciliation` | viewer | Run history |
| GET | `/reconciliation/samples/{advertiser|platform}` | viewer | Download synthetic sample CSVs |
| GET | `/reconciliation/{run_id}` | viewer | Summary + items (`category` filter) |
| GET | `/reconciliation/{run_id}/report.csv` | viewer | Downloadable report (formula-injection safe) |
| GET | `/investigations` | viewer | History: `q, intent, severity, conversation_id, page, page_size` |
| GET | `/investigations/{id}` | viewer | Full stored investigation |
| GET | `/qa/suites` | viewer | Allow-listed suites + targets |
| POST | `/qa/run` | analyst | `{suite}` (enum) → `202 {run_id}`; `409` if a run is active |
| GET | `/qa/executions` | viewer | Run headers, or tests of `run_id` |
| GET | `/qa/artifacts/{run_id}/{screenshots|browser_logs}/{name}` | viewer | Failure artifacts (tenant-checked, path-traversal safe) |
| GET | `/settings` | viewer | Thresholds, AI, security, QA config |
| PUT | `/settings/thresholds` | admin | Update tenant thresholds (validated ranges, audited) |
| GET | `/audit-logs` | admin | Audit trail (`action` prefix filter) |
| GET | `/publishers`, `/advertisers` | viewer | Reference data (tokens masked) |

Non-API: `GET /qa-reports/{run_id}/...` serves generated Allure HTML reports.

## Investigation result schema (all investigation endpoints)

```jsonc
{
  "id": "…", "intent": "ATTRIBUTION_INVESTIGATION", "workflow": "click_lifecycle",
  "title": "…", "summary": "deterministic summary",
  "entities": {"campaign_id","advertiser_id","publisher_id","click_id","transaction_id", "…_name"},
  "severity": "info|low|medium|high|critical", "confidence": "low|medium|high",
  "issue_category": "Missing click ID in advertiser postback",
  "issues": [{"code","category","title","description","severity","kind":"fact","evidence_refs"}],
  "checks": [{"step","key","title","status":"pass|fail|warn|skip|unknown","detail","timestamp","evidence_refs"}],
  "evidence": [{"source","reference","label","kind","observed_at","data"}],
  "metrics": {}, "tables": {},
  "root_cause": {"summary","confirmed_facts","probable_causes":[{"cause","confidence","supporting_evidence"}],
                  "alternative_explanations","missing_evidence","recommended_actions","confidence"},
  "recommended_actions": [], "timestamps": {},
  "ai": {"source":"demo|claude|claude_error_fallback_demo","model","note","usage"},
  "data_origin": "synthetic"
}
```

## Example

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.sentinel","password":"Analyst@123"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -s -X POST localhost:8000/api/v1/ai/chat -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"message":"Investigate click ID CLK102"}'
```
