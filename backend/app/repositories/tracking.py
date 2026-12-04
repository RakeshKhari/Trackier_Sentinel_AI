"""Tenant-scoped, read-only data access functions.

These are the ONLY data-access paths available to agents. Every query is filtered by tenant_id
supplied from the authenticated principal; the LLM never generates SQL.
"""
from __future__ import annotations

from datetime import datetime
from functools import cached_property

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Advertiser,
    AdvertiserPostback,
    Campaign,
    CampaignMetric,
    CampaignPublisher,
    Click,
    Conversion,
    PostbackProfile,
    Publisher,
    PublisherPostback,
)


class TrackingRepository:
    def __init__(self, db: Session, tenant_id: int):
        self.db = db
        self.tenant_id = tenant_id

    # ---------- reference data ----------
    @cached_property
    def campaigns(self) -> dict[int, Campaign]:
        return {c.id: c for c in self.db.scalars(select(Campaign).where(Campaign.tenant_id == self.tenant_id).order_by(Campaign.external_id))}

    @cached_property
    def advertisers(self) -> dict[int, Advertiser]:
        return {a.id: a for a in self.db.scalars(select(Advertiser).where(Advertiser.tenant_id == self.tenant_id))}

    @cached_property
    def publishers(self) -> dict[int, Publisher]:
        return {p.id: p for p in self.db.scalars(select(Publisher).where(Publisher.tenant_id == self.tenant_id).order_by(Publisher.external_id))}

    def campaign_by_ext(self, ext: str | None) -> Campaign | None:
        if not ext:
            return None
        return next((c for c in self.campaigns.values() if c.external_id == ext.upper()), None)

    def publisher_by_ext(self, ext: str | None) -> Publisher | None:
        if not ext:
            return None
        return next((p for p in self.publishers.values() if p.external_id == ext.upper()), None)

    def advertiser_by_ext(self, ext: str | None) -> Advertiser | None:
        if not ext:
            return None
        return next((a for a in self.advertisers.values() if a.external_id == ext.upper()), None)

    def camp_ext(self, cid: int | None) -> str | None:
        return self.campaigns[cid].external_id if cid in self.campaigns else None

    def pub_ext(self, pid: int | None) -> str | None:
        return self.publishers[pid].external_id if pid in self.publishers else None

    def adv_ext(self, aid: int | None) -> str | None:
        return self.advertisers[aid].external_id if aid in self.advertisers else None

    def is_publisher_assigned(self, campaign_id: int, publisher_id: int) -> bool:
        return self.db.scalar(select(func.count()).select_from(CampaignPublisher).where(
            CampaignPublisher.tenant_id == self.tenant_id, CampaignPublisher.campaign_id == campaign_id,
            CampaignPublisher.publisher_id == publisher_id)) > 0

    def has_assignment_data(self) -> bool:
        return self.db.scalar(select(func.count()).select_from(CampaignPublisher).where(CampaignPublisher.tenant_id == self.tenant_id)) > 0

    def assigned_publishers(self, campaign_id: int) -> list[str]:
        rows = self.db.scalars(select(CampaignPublisher.publisher_id).where(
            CampaignPublisher.tenant_id == self.tenant_id, CampaignPublisher.campaign_id == campaign_id))
        return sorted(self.pub_ext(r) or "?" for r in rows)

    # ---------- events ----------
    def get_click(self, click_id: str) -> Click | None:
        return self.db.scalar(select(Click).where(Click.tenant_id == self.tenant_id, Click.click_id == click_id))

    def click_exists_many(self, click_ids: set[str]) -> set[str]:
        found: set[str] = set()
        ids = list(click_ids)
        for i in range(0, len(ids), 500):
            found.update(self.db.scalars(select(Click.click_id).where(Click.tenant_id == self.tenant_id, Click.click_id.in_(ids[i:i + 500]))))
        return found

    def postbacks_for_click(self, click_id: str) -> list[AdvertiserPostback]:
        """Postbacks whose parsed click_id matches, plus postbacks carrying the value in any raw parameter."""
        exact = list(self.db.scalars(select(AdvertiserPostback).where(
            AdvertiserPostback.tenant_id == self.tenant_id, AdvertiserPostback.click_id == click_id)))
        raw = list(self.db.scalars(select(AdvertiserPostback).where(
            AdvertiserPostback.tenant_id == self.tenant_id, AdvertiserPostback.click_id.is_(None),
            AdvertiserPostback.raw_query.like(f"%={click_id}%"))))
        raw = [p for p in raw if any(v == click_id for v in _qs_values(p.raw_query))]
        return exact + raw

    def postbacks_by_txn(self, txn: str) -> list[AdvertiserPostback]:
        return list(self.db.scalars(select(AdvertiserPostback).where(
            AdvertiserPostback.tenant_id == self.tenant_id, AdvertiserPostback.transaction_id == txn)))

    def postbacks(self, campaign_ext: str | None = None, advertiser_id: int | None = None, since: datetime | None = None,
                  status: str | None = None) -> list[AdvertiserPostback]:
        q = select(AdvertiserPostback).where(AdvertiserPostback.tenant_id == self.tenant_id)
        if campaign_ext:
            q = q.where(AdvertiserPostback.campaign_ref == campaign_ext)
        if advertiser_id:
            q = q.where(AdvertiserPostback.advertiser_id == advertiser_id)
        if since:
            q = q.where(AdvertiserPostback.received_at >= since)
        if status:
            q = q.where(AdvertiserPostback.processing_status == status)
        return list(self.db.scalars(q.order_by(AdvertiserPostback.received_at)))

    def conversions_for_click(self, click_id: str) -> list[Conversion]:
        return list(self.db.scalars(select(Conversion).where(Conversion.tenant_id == self.tenant_id, Conversion.click_id == click_id)))

    def conversions(self, campaign_id: int | None = None, publisher_id: int | None = None) -> list[Conversion]:
        q = select(Conversion).where(Conversion.tenant_id == self.tenant_id)
        if campaign_id:
            q = q.where(Conversion.campaign_id == campaign_id)
        if publisher_id:
            q = q.where(Conversion.publisher_id == publisher_id)
        return list(self.db.scalars(q.order_by(Conversion.conversion_time)))

    def conversions_by_txn(self, txn: str) -> list[Conversion]:
        return list(self.db.scalars(select(Conversion).where(Conversion.tenant_id == self.tenant_id, Conversion.transaction_id == txn)))

    def publisher_postbacks_for_conversion(self, conversion_id: int) -> list[PublisherPostback]:
        return list(self.db.scalars(select(PublisherPostback).where(
            PublisherPostback.tenant_id == self.tenant_id, PublisherPostback.conversion_id == conversion_id)))

    def publisher_postbacks(self, publisher_id: int | None = None, status: str | None = None) -> list[PublisherPostback]:
        q = select(PublisherPostback).where(PublisherPostback.tenant_id == self.tenant_id)
        if publisher_id:
            q = q.where(PublisherPostback.publisher_id == publisher_id)
        if status:
            q = q.where(PublisherPostback.status == status)
        return list(self.db.scalars(q.order_by(PublisherPostback.sent_at)))

    def metrics(self, campaign_id: int | None = None) -> list[CampaignMetric]:
        q = select(CampaignMetric).where(CampaignMetric.tenant_id == self.tenant_id)
        if campaign_id:
            q = q.where(CampaignMetric.campaign_id == campaign_id)
        return list(self.db.scalars(q.order_by(CampaignMetric.day)))

    def clicks(self, campaign_id: int | None = None, publisher_id: int | None = None) -> list[Click]:
        q = select(Click).where(Click.tenant_id == self.tenant_id)
        if campaign_id:
            q = q.where(Click.campaign_id == campaign_id)
        if publisher_id:
            q = q.where(Click.publisher_id == publisher_id)
        return list(self.db.scalars(q))

    def data_end(self) -> datetime | None:
        return self.db.scalar(select(func.max(Click.clicked_at)).where(Click.tenant_id == self.tenant_id))

    def profiles(self) -> list[PostbackProfile]:
        return list(self.db.scalars(select(PostbackProfile).where(PostbackProfile.tenant_id == self.tenant_id).order_by(PostbackProfile.id)))

    def profile(self, profile_id: int) -> PostbackProfile | None:
        p = self.db.get(PostbackProfile, profile_id)
        return p if p and p.tenant_id == self.tenant_id else None


def _qs_values(raw: str) -> list[str]:
    from urllib.parse import parse_qsl

    return [v for _, v in parse_qsl(raw or "", keep_blank_values=True)]
