"""Normalized relational schema. Every business table carries tenant_id; money uses Numeric (Decimal)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Float,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

MONEY = Numeric(14, 4)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # stored as naive UTC


def new_uuid() -> str:
    return uuid.uuid4().hex


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # admin | analyst | viewer
    password_hash: Mapped[str] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Advertiser(Base):
    __tablename__ = "advertisers"
    __table_args__ = (UniqueConstraint("tenant_id", "external_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(32))  # ADV001
    name: Mapped[str] = mapped_column(String(200))
    postback_profile_id: Mapped[int | None] = mapped_column(ForeignKey("postback_profiles.id"), nullable=True)
    # Transaction-ID uniqueness scope is a business rule: advertiser | campaign | global | none
    txn_uniqueness_scope: Mapped[str | None] = mapped_column(String(16), nullable=True)
    security_token_masked: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Publisher(Base):
    __tablename__ = "publishers"
    __table_args__ = (UniqueConstraint("tenant_id", "external_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(32))  # PUB001
    name: Mapped[str] = mapped_column(String(200))
    postback_url_template: Mapped[str | None] = mapped_column(Text, nullable=True)  # secrets masked
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (UniqueConstraint("tenant_id", "external_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(32))  # CMP001
    name: Mapped[str] = mapped_column(String(200))
    advertiser_id: Mapped[int] = mapped_column(ForeignKey("advertisers.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    payout_model: Mapped[str] = mapped_column(String(16), default="CPA")
    default_revenue: Mapped[Decimal] = mapped_column(MONEY)
    default_payout: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    advertiser: Mapped[Advertiser] = relationship()


class CampaignPublisher(Base):
    """Publisher assignment (which publishers may run which campaigns)."""

    __tablename__ = "campaign_publishers"
    __table_args__ = (UniqueConstraint("campaign_id", "publisher_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"))
    publisher_id: Mapped[int] = mapped_column(ForeignKey("publishers.id"))


class Click(Base):
    __tablename__ = "clicks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "click_id"),
        Index("ix_clicks_tenant_time", "tenant_id", "clicked_at"),
        Index("ix_clicks_tenant_campaign", "tenant_id", "campaign_id"),
        Index("ix_clicks_tenant_publisher", "tenant_id", "publisher_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    click_id: Mapped[str] = mapped_column(String(64))
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"))
    publisher_id: Mapped[int] = mapped_column(ForeignKey("publishers.id"))
    ip: Mapped[str] = mapped_column(String(64))
    country: Mapped[str] = mapped_column(String(2))
    user_agent: Mapped[str] = mapped_column(String(400))
    device: Mapped[str] = mapped_column(String(32))
    sub1: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tracking_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    clicked_at: Mapped[datetime] = mapped_column(DateTime)


class AdvertiserPostback(Base):
    __tablename__ = "advertiser_postbacks"
    __table_args__ = (
        Index("ix_advpb_tenant_click", "tenant_id", "click_id"),
        Index("ix_advpb_tenant_txn", "tenant_id", "transaction_id"),
        Index("ix_advpb_tenant_time", "tenant_id", "received_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    postback_ref: Mapped[str] = mapped_column(String(40), unique=True)  # APB-000001
    advertiser_id: Mapped[int] = mapped_column(ForeignKey("advertisers.id"))
    campaign_ref: Mapped[str | None] = mapped_column(String(32), nullable=True)  # campaign the advertiser referenced
    click_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # extracted click id (may be missing)
    transaction_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    status_sent: Mapped[str | None] = mapped_column(String(16), nullable=True)
    raw_query: Mapped[str] = mapped_column(Text)  # secrets masked before storage
    token_status: Mapped[str] = mapped_column(String(16), default="valid")  # valid | invalid | missing
    conversion_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # advertiser-reported
    received_at: Mapped[datetime] = mapped_column(DateTime)
    processing_status: Mapped[str] = mapped_column(String(16))  # accepted | rejected
    error_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    http_status: Mapped[int] = mapped_column(Integer, default=200)
    source_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Conversion(Base):
    __tablename__ = "conversions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "conversion_ref"),
        Index("ix_conv_tenant_txn", "tenant_id", "transaction_id"),
        Index("ix_conv_tenant_campaign", "tenant_id", "campaign_id"),
        Index("ix_conv_tenant_time", "tenant_id", "conversion_time"),
        Index("ix_conv_tenant_click", "tenant_id", "click_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    conversion_ref: Mapped[str] = mapped_column(String(40))  # CNV-000001
    click_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"))
    publisher_id: Mapped[int] = mapped_column(ForeignKey("publishers.id"))
    advertiser_id: Mapped[int] = mapped_column(ForeignKey("advertisers.id"))
    advertiser_postback_id: Mapped[int | None] = mapped_column(ForeignKey("advertiser_postbacks.id"), nullable=True)
    transaction_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16))  # approved | pending | rejected
    revenue: Mapped[Decimal] = mapped_column(MONEY)
    payout: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    goal: Mapped[str] = mapped_column(String(32), default="default")
    conversion_time: Mapped[datetime] = mapped_column(DateTime)  # original event time (UTC)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class PublisherPostback(Base):
    __tablename__ = "publisher_postbacks"
    __table_args__ = (Index("ix_pubpb_tenant_conv", "tenant_id", "conversion_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    conversion_id: Mapped[int] = mapped_column(ForeignKey("conversions.id"))
    publisher_id: Mapped[int] = mapped_column(ForeignKey("publishers.id"))
    url_masked: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # success | failed
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    error_message: Mapped[str | None] = mapped_column(String(300), nullable=True)
    response_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime)


class CampaignMetric(Base):
    """Daily reporting roll-up, computed deterministically from event tables."""

    __tablename__ = "campaign_metrics"
    __table_args__ = (UniqueConstraint("tenant_id", "campaign_id", "day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"))
    day: Mapped[date] = mapped_column(Date)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    conversions: Mapped[int] = mapped_column(Integer, default=0)
    approved: Mapped[int] = mapped_column(Integer, default=0)
    pending: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    revenue: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    payout: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    adv_postbacks: Mapped[int] = mapped_column(Integer, default=0)
    adv_postbacks_failed: Mapped[int] = mapped_column(Integer, default=0)
    pub_postbacks: Mapped[int] = mapped_column(Integer, default=0)
    pub_postbacks_failed: Mapped[int] = mapped_column(Integer, default=0)


class PostbackProfile(Base):
    """Configurable integration profile + macro registry (no assumed vendor-specific macros)."""

    __tablename__ = "postback_profiles"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    integration_type: Mapped[str] = mapped_column(String(16))  # advertiser | publisher
    description: Mapped[str] = mapped_column(Text, default="")
    macro_open: Mapped[str] = mapped_column(String(4), default="{")
    macro_close: Mapped[str] = mapped_column(String(4), default="}")
    # canonical field -> {"param": str, "macro": str, "required": bool}
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    require_https: Mapped[bool] = mapped_column(Boolean, default=True)
    is_example: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Investigation(Base):
    __tablename__ = "investigations"
    __table_args__ = (Index("ix_inv_tenant_time", "tenant_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_uuid)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    query: Mapped[str] = mapped_column(Text)
    intent: Mapped[str] = mapped_column(String(48))
    workflow: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[str] = mapped_column(String(16))
    ai_source: Mapped[str] = mapped_column(String(32))  # demo | claude | claude_unavailable_demo
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    evidence: Mapped[list["InvestigationEvidence"]] = relationship(cascade="all, delete-orphan")


class InvestigationEvidence(Base):
    __tablename__ = "investigation_evidence"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    source: Mapped[str] = mapped_column(String(64))  # table/service name
    reference: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(16))  # fact | hypothesis
    label: Mapped[str] = mapped_column(String(300))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Anomaly(Base):
    __tablename__ = "anomalies"
    __table_args__ = (Index("ix_anom_tenant_time", "tenant_id", "detected_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id"), nullable=True)
    publisher_id: Mapped[int | None] = mapped_column(ForeignKey("publishers.id"), nullable=True)
    source: Mapped[str] = mapped_column(String(32))  # campaign_health | traffic
    anomaly_type: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    metric: Mapped[str] = mapped_column(String(64))
    baseline_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    observed_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open")
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_uuid)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    source: Mapped[str] = mapped_column(String(16))  # upload | sample
    advertiser_filename: Mapped[str | None] = mapped_column(String(200), nullable=True)
    platform_filename: Mapped[str | None] = mapped_column(String(200), nullable=True)
    summary: Mapped[dict] = mapped_column(JSON)
    items: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_tenant_time", "tenant_id", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    resource: Mapped[str | None] = mapped_column(String(128), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), default="success")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestExecution(Base):
    __tablename__ = "test_executions"
    __table_args__ = (Index("ix_qa_tenant_run", "tenant_id", "run_id"),)
    __test__ = False  # keep pytest from collecting this class
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    run_id: Mapped[str] = mapped_column(String(32))
    suite: Mapped[str] = mapped_column(String(64))
    test_name: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16))  # queued | running | passed | failed | skipped | error
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    stack_trace: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    artifacts: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
