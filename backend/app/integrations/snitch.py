"""Pushes Sentinel's findings to Snitch, which phones the person who owns the client account.

Sentinel finds the problem in the tracking data; Snitch decides who hears about it and calls them.
Each finding becomes one event on Snitch's generic webhook:
{client, feature, whatFailed, when, source, details}.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import Advertiser, Campaign
from app.services.dashboard import overview

log = logging.getLogger("sentinel.snitch")

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
SNITCH_SOURCE = "trackier-sentinel"
SNITCH_TIMEOUT_SECONDS = 5.0

# Findings already sent, per tenant, so a timer never phones twice about the same thing.
_sent: set[tuple[int, str]] = set()


def _campaign_advertisers(db: Session, tenant_id: int) -> dict[str, str]:
    """CMP001 -> advertiser name, the client Snitch looks up in its directory."""
    rows = db.execute(
        select(Campaign.external_id, Advertiser.name)
        .join(Advertiser, Advertiser.id == Campaign.advertiser_id)
        .where(Campaign.tenant_id == tenant_id)
    )
    return {campaign_id: advertiser for campaign_id, advertiser in rows}


def _campaign_in(title: str, advertisers: dict[str, str]) -> str | None:
    return next((campaign_id for campaign_id in advertisers if campaign_id in title), None)


def finding_to_event(alert: dict, advertisers: dict[str, str], data_source: str) -> dict:
    """One dashboard alert -> one Snitch event."""
    title = alert.get("title", "")
    campaign_id = _campaign_in(title, advertisers)
    subject = title.split(":")[0].strip() if ":" in title else alert.get("type", "finding")
    return {
        "client": advertisers.get(campaign_id, "unknown") if campaign_id else "unknown",
        "feature": f"{alert.get('type', 'finding')} {subject}",
        "whatFailed": title,
        "when": datetime.now(timezone.utc).isoformat(),
        "source": SNITCH_SOURCE,
        "details": {
            "detail": alert.get("detail"),
            "severity": alert.get("severity"),
            "campaign": campaign_id,
            "sentinelLink": alert.get("link"),
            "dataOrigin": data_source,
        },
    }


def findings_for_snitch(db: Session, tenant_id: int) -> list[dict]:
    """Current alerts at or above the configured severity, as Snitch events."""
    settings = get_settings()
    report = overview(db, tenant_id)
    min_rank = SEVERITY_RANK[settings.snitch_min_severity]
    advertisers = _campaign_advertisers(db, tenant_id)
    data_source = str(report.get("data_origin", "synthetic"))
    return [
        finding_to_event(alert, advertisers, data_source)
        for alert in report.get("alerts", [])
        if SEVERITY_RANK.get(alert.get("severity", "info"), 0) >= min_rank
    ]


def push_to_snitch(db: Session, tenant_id: int, only_new: bool = True) -> dict:
    """Sends findings to Snitch. Returns what was sent, skipped and failed."""
    url = get_settings().snitch_webhook_url
    if not url:
        return {"sent": 0, "skipped": 0, "failed": 0, "note": "SNITCH_WEBHOOK_URL is not set; nothing sent"}
    sent = skipped = failed = 0
    with httpx.Client(timeout=SNITCH_TIMEOUT_SECONDS) as client:
        for event in findings_for_snitch(db, tenant_id):
            key = (tenant_id, event["whatFailed"])
            if only_new and key in _sent:
                skipped += 1
                continue
            try:
                client.post(url, json=event).raise_for_status()
                _sent.add(key)
                sent += 1
            except httpx.HTTPError:
                log.exception("snitch push failed for %s", event["whatFailed"])
                failed += 1
    return {"sent": sent, "skipped": skipped, "failed": failed}
