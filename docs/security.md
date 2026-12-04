# Security

| Control | Implementation |
|---|---|
| Authentication | PBKDF2-SHA256 password hashes (120k iterations); HMAC-SHA256 signed bearer tokens with expiry (`core/security.py`). Empty/short `SECRET_KEY` is replaced by a random per-process key, never an empty key. |
| Authorization | Roles viewer < analyst < admin enforced per endpoint via dependencies. |
| Tenant isolation | Tenant comes only from the verified token; repository queries always filter `tenant_id`; cross-tenant IDs return 404. Tested with a second tenant that re-uses identical external IDs. |
| Input validation | Pydantic schemas with patterns/lengths/ranges; IDs restricted to `[A-Za-z0-9_-]`; validation errors never echo input. |
| Rate limiting | Sliding window keyed by the *verified* token's user (unauthenticated traffic uses a separate per-IP bucket and cannot exhaust a user's budget); default, AI, login buckets (in-process; use Redis for multi-instance). Login runs PBKDF2 for unknown e-mails too (no timing enumeration). |
| Secret masking | Security tokens masked at ingestion (`ab****yz`), in validator output, in evidence, in logs (`SecretMaskingFilter`), never sent to Claude. API key only server-side; never returned by any endpoint. |
| Safe errors | Global handlers: generic 500 with request ID; no stack traces to clients. |
| File uploads | `.csv` only, content-type allow-list, 2 MB limit (read with bound), UTF-8 + no binary, required columns, row limit, decimal/timestamp/status validation. Exports neutralize spreadsheet formula injection. |
| LLM safety | Claude has no tools; angle brackets in untrusted data are escaped so it cannot close the `<evidence>` wrapper; pasted URLs are masked before reaching Claude or the history; evidence wrapped in `<evidence>` tags with explicit "untrusted data" rules; control characters stripped and strings truncated; structured outputs validated; fabrication guard rejects unknown identifiers; refusals and truncation handled; deterministic fallback labelled. |
| No LLM SQL / shell | Agents use predefined repository functions only. QA runner executes only allow-listed suite keys with a fixed argv; no user input reaches the subprocess; `ANTHROPIC_API_KEY` stripped from the test environment. |
| Read-only integration | Nothing calls external endpoints; postback validation is static analysis; no configuration of real platforms is changed. |
| Audit | Logins (success/failure), investigations, validations, reconciliations, traffic analyses, QA runs, profile and threshold changes → `audit_logs`. |
| HTTP headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `X-Request-ID`; CORS restricted to configured origins. |
| Artifacts | Screenshots/logs served through an authenticated, tenant-checked, path-traversal-safe endpoint. |

## Known limitations

- Allure HTML reports (`/qa-reports/{run_id}/…`) are served without auth so the static report can load its assets;
  run IDs are random 128-bit values and contain only synthetic test data. Put behind SSO in production.
- Token stored in `localStorage` (XSS exposure); production should use httpOnly cookies + CSRF protection.
- In-process rate limiter and QA-run lock are per instance.
- Demo credentials are seeded for local development only — disable `AUTO_SEED` and rotate users elsewhere.
