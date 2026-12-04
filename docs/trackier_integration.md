# Connecting a real Trackier network (e.g. demo.trackier.io)

Sentinel imports a Trackier network **read-only** into its own tenant and runs every investigation, health,
traffic and reconciliation engine on that data. The synthetic demo tenant is untouched; the UI badge always shows
which data you are looking at ("Synthetic demo data" vs "Trackier · demo.trackier.io · read-only import").

## API contract (verified)
Source: Trackier's official OpenAPI spec, <https://github.com/trackier/api-docs> (`admin-openapi-1.2.59.yaml`,
"Trackier Admin API Docs", v2), and the Trackier help-center articles linked below.

| Data | Endpoint (GET, `https://api.trackier.com`) | Pagination | Maps to |
|---|---|---|---|
| Advertisers | `/v2/advertisers` | `lastId` | `advertisers` |
| Publishers | `/v2/publishers` | `lastId` | `publishers` |
| Campaigns | `/v2/campaigns` | `lastId` | `campaigns` |
| Clicks | `/v2/reports/clicks` (`fields[]` campaign_id, publisher_id, ipaddr, ua, country, created, p1, is_bot; `zone`) | `pageToken` | `clicks` |
| Conversions | `/v2/network/conversions` (`start`/`end`, `zone`) | `page`+`limit` | `conversions` (+ a derived accepted postback record, prefixed `CONV-`) |
| Failed inbound postbacks | `/v2/network/postbacklogs` | `page`+`limit` | `advertiser_postbacks` (rejected; error mapped to missing/unknown click id) |
| Publisher postbacks sent | `/v2/reports/postback` | `page`+`limit` | `publisher_postbacks` |

Auth: header `x-api-key` (Trackier panel → **Automation → API** → Global API Key). Calls must come from an IP that is
**whitelisted** on that page ([help 8693804](https://help.trackier.com/en/articles/8693804-quick-help-how-to-configure-and-work-with-admin-api),
[help 6984075](https://help.trackier.com/en/articles/6984075-where-to-find-the-global-api-key)). Documented rate
limit: 50 calls / 10 s per network; Sentinel throttles itself to 40 / 10 s and retries 429/5xx with backoff.

## Safety
- Trackier documents **no read-only key**: the Global API Key can also change data (e.g. `editConv`). Sentinel
  therefore enforces read-only **in code**: `TrackierClient` exposes only `GET` and refuses any path outside an
  allow-list of listing/reporting endpoints (tested).
- The key lives only in the backend `.env`, is never logged, never returned by any endpoint and never sent to Claude.
  Tokens inside Trackier log URLs (`security_token`, publisher tokens) are masked on import.
- Rotate the key in the panel if it is ever exposed.

## What is not imported (shown as *unknown*, never guessed)
- Publisher ↔ campaign assignments: the "publisher mapping" check reports **unknown**.
- Campaign payout/revenue terms (`/v2/campaigns/{id}/payouts` is not called): uncredited-payout amounts are not shown.
- Raw URLs of *successful* inbound postbacks (only failures are logged by Trackier): accepted postbacks are
  represented by the conversion record (`CONV-` prefix, no sale amount, token status unknown).
- Conversion statuses are mapped approved→approved, pending/extended→pending, rejected/cancelled→rejected.

## Run it
```bash
# backend/.env or .env (never commit):
TRACKIER_API_KEY=<global api key>
TRACKIER_NETWORK=demo.trackier.io          # label shown in the UI
TRACKIER_TIMEZONE=UTC

.venv/bin/python scripts/trackier_sync.py --check                                   # verifies key + IP whitelist
.venv/bin/python scripts/trackier_sync.py --days 7 --admin-email you@company.com    # import + create a login
```
Sign in with that account: every screen now runs on demo.trackier.io data. Admins can re-sync from
**Settings → Trackier integration**. Limits: `TRACKIER_MAX_CLICKS` (default 100,000) and `TRACKIER_MAX_CONVERSIONS`
(50,000); if a cap is hit, the warning is stored and shown in Settings.

## Status of this integration
Built and tested against an in-process fake that follows the official spec's shapes (`backend/tests/test_trackier_import.py`).
It has **not yet been run against demo.trackier.io**: no API key was available in this environment. Field names
marked "partly documented" in the spec (debug postback log row key `data`, postback-sent `status`) are parsed
tolerantly; verify the first real import's counts in Settings.
