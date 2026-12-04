"""Per-tenant business thresholds. Defaults are conservative and fully configurable via Settings API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.entities import Tenant


class TenantThresholds(BaseModel):
    # Attribution / postbacks
    postback_delay_window_hours: float = Field(24, ge=0.5, le=24 * 60, description="Max expected gap between advertiser-reported conversion time and postback receipt")
    attribution_window_days: int = Field(30, ge=1, le=365)
    txn_uniqueness_scope: Literal["advertiser", "campaign", "global", "none"] = "advertiser"
    # Campaign health
    recent_window_days: int = Field(7, ge=1, le=30)
    baseline_window_days: int = Field(21, ge=3, le=90)
    cvr_drop_threshold_pct: float = Field(40, ge=5, le=100, description="Relative CVR decline that raises an anomaly")
    volume_change_threshold_pct: float = Field(50, ge=5, le=500)
    rejected_rate_threshold_pct: float = Field(15, ge=1, le=100)
    postback_failure_threshold_pct: float = Field(5, ge=0.1, le=100)
    min_baseline_conversions: int = Field(10, ge=1, le=10_000)
    # Traffic
    spike_zscore: float = Field(4.0, ge=1.5, le=20)
    ip_concentration_pct: float = Field(20, ge=1, le=100)
    geo_concentration_pct: float = Field(85, ge=10, le=100)
    ua_concentration_pct: float = Field(60, ge=10, le=100)
    min_click_to_conversion_seconds: int = Field(10, ge=1, le=3600)
    min_clicks_for_traffic_analysis: int = Field(50, ge=5, le=100_000)
    # Reconciliation
    revenue_tolerance: float = Field(0.01, ge=0, le=1000)


def get_thresholds(db: Session, tenant_id: int) -> TenantThresholds:
    tenant = db.get(Tenant, tenant_id)
    raw = (tenant.settings or {}).get("thresholds", {}) if tenant else {}
    return TenantThresholds(**raw)


def save_thresholds(db: Session, tenant_id: int, thresholds: TenantThresholds) -> TenantThresholds:
    tenant = db.get(Tenant, tenant_id)
    assert tenant is not None
    settings = dict(tenant.settings or {})
    settings["thresholds"] = thresholds.model_dump()
    tenant.settings = settings
    db.commit()
    return thresholds
