"""Deterministic reporting roll-up: rebuilds daily campaign_metrics from event tables."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.entities import (
    AdvertiserPostback,
    Campaign,
    CampaignMetric,
    Click,
    Conversion,
    PublisherPostback,
)


def rebuild_campaign_metrics(db: Session, tenant_id: int) -> int:
    camp_by_ext = {c.external_id: c.id for c in db.scalars(select(Campaign).where(Campaign.tenant_id == tenant_id))}
    agg: dict[tuple[int, object], dict] = defaultdict(lambda: {
        "clicks": 0, "conversions": 0, "approved": 0, "pending": 0, "rejected": 0,
        "revenue": Decimal("0"), "payout": Decimal("0"),
        "adv_postbacks": 0, "adv_postbacks_failed": 0, "pub_postbacks": 0, "pub_postbacks_failed": 0,
    })
    for cid, at in db.execute(select(Click.campaign_id, Click.clicked_at).where(Click.tenant_id == tenant_id)):
        agg[(cid, at.date())]["clicks"] += 1
    conv_campaign: dict[int, int] = {}
    for conv in db.scalars(select(Conversion).where(Conversion.tenant_id == tenant_id)):
        conv_campaign[conv.id] = conv.campaign_id
        a = agg[(conv.campaign_id, conv.conversion_time.date())]
        a["conversions"] += 1
        a[conv.status] += 1
        if conv.status != "rejected":
            a["revenue"] += Decimal(conv.revenue)
            a["payout"] += Decimal(conv.payout)
    for ref, received, status in db.execute(
        select(AdvertiserPostback.campaign_ref, AdvertiserPostback.received_at, AdvertiserPostback.processing_status)
        .where(AdvertiserPostback.tenant_id == tenant_id)
    ):
        cid = camp_by_ext.get(ref or "")
        if cid is None:
            continue
        a = agg[(cid, received.date())]
        a["adv_postbacks"] += 1
        if status != "accepted":
            a["adv_postbacks_failed"] += 1
    for conv_id, sent, status in db.execute(
        select(PublisherPostback.conversion_id, PublisherPostback.sent_at, PublisherPostback.status)
        .where(PublisherPostback.tenant_id == tenant_id)
    ):
        cid = conv_campaign.get(conv_id)
        if cid is None:
            continue
        a = agg[(cid, sent.date())]
        a["pub_postbacks"] += 1
        if status != "success":
            a["pub_postbacks_failed"] += 1

    db.execute(delete(CampaignMetric).where(CampaignMetric.tenant_id == tenant_id))
    db.add_all(CampaignMetric(tenant_id=tenant_id, campaign_id=cid, day=day, **vals) for (cid, day), vals in agg.items())
    db.commit()
    return len(agg)
