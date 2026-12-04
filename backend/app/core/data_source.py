"""Per-tenant data source: the single source of truth for how data is labelled everywhere (API + UI).

A tenant is either `synthetic` (seeded demo data) or `trackier` (records imported READ-ONLY from a Trackier
network such as demo.trackier.io). Nothing may present synthetic data as live, or imported data as synthetic.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models.entities import Tenant


class DataSource(BaseModel):
    type: Literal["synthetic", "trackier"] = "synthetic"
    network: str | None = None          # e.g. "demo.trackier.io"
    last_sync_at: str | None = None     # ISO timestamp of the last completed read-only import
    last_sync_status: str | None = None
    window_start: str | None = None
    window_end: str | None = None
    read_only: bool = True

    @property
    def label(self) -> str:
        if self.type == "trackier":
            return f"trackier:{self.network}"
        return "synthetic"

    @property
    def display(self) -> str:
        if self.type == "trackier":
            when = f" · synced {self.last_sync_at[:16].replace('T', ' ')} UTC" if self.last_sync_at else " · not yet synced"
            return f"Trackier data ({self.network}, read-only import{when})"
        return "Synthetic demo data"


def get_data_source(db: Session, tenant_id: int) -> DataSource:
    tenant = db.get(Tenant, tenant_id)
    raw = (tenant.settings or {}).get("data_source") if tenant else None
    return DataSource(**raw) if raw else DataSource()


def set_data_source(db: Session, tenant_id: int, ds: DataSource) -> DataSource:
    tenant = db.get(Tenant, tenant_id)
    assert tenant is not None
    settings = dict(tenant.settings or {})
    settings["data_source"] = ds.model_dump()
    tenant.settings = settings
    db.commit()
    return ds
