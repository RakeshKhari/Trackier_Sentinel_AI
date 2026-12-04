# Snitch integration

Sentinel finds problems in tracking data. [Snitch](https://github.com/trackier/no-cap-clanker-commanders) decides who has to hear about them and phones that person. This integration sends Sentinel's findings to Snitch.

## What is sent

Each dashboard alert at or above `SNITCH_MIN_SEVERITY` becomes one Snitch event, posted to Snitch's generic webhook:

```json
{
  "client": "FinSave Bank",
  "feature": "campaign CMP001",
  "whatFailed": "CMP001: Conversion rate down 87%",
  "when": "2026-12-05T10:00:00Z",
  "source": "trackier-sentinel",
  "details": { "detail": "...", "severity": "critical", "campaign": "CMP001", "sentinelLink": "/campaigns/CMP001", "dataOrigin": "synthetic" }
}
```

The client is the campaign's advertiser, so Snitch can find the account owner (CSM). Each finding is sent once per process run.

## Settings (`.env`)

| Key | Default | Meaning |
|---|---|---|
| `SNITCH_WEBHOOK_URL` | empty | Snitch's webhook, e.g. `http://127.0.0.1:4600/webhooks/generic`. Empty = nothing is sent. |
| `SNITCH_AUTO_PUSH` | `false` | `true` pushes new findings on a timer for every tenant. |
| `SNITCH_PUSH_EVERY_SECONDS` | `300` | Timer interval when auto push is on. |
| `SNITCH_MIN_SEVERITY` | `high` | `medium`, `high` or `critical`. |

## Sending by hand

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/snitch/push
```

Needs the analyst role or above. Returns `{"sent", "skipped", "failed"}`; `?only_new=false` resends everything. Each push is written to the audit log as `snitch.push`.

## Code

- `backend/app/integrations/snitch.py` builds and sends the events.
- `backend/app/api/routes_core.py` holds the push endpoint.
- `backend/app/main.py` runs the optional timer.
- `backend/tests/test_snitch.py` covers the mapping, the severity filter, no URL, send once, and the role check.
