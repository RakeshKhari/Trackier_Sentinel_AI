"""Agent 2 - Data Retrieval Agent.

Resolves entity references through approved, tenant-scoped repository functions and returns structured
context with source references. It never fabricates data: unknown entities are reported as not found.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.agents.intent_classifier import ExtractedEntities
from app.repositories.tracking import TrackingRepository


class EntityResolution(BaseModel):
    kind: str
    requested: str
    found: bool
    source: str
    display: str | None = None


class RetrievalContext(BaseModel):
    resolutions: list[EntityResolution] = Field(default_factory=list)
    data_window: dict = Field(default_factory=dict)

    @property
    def unresolved(self) -> list[EntityResolution]:
        return [r for r in self.resolutions if not r.found]


class DataRetrievalAgent:
    def __init__(self, repo: TrackingRepository):
        self.repo = repo

    def resolve(self, ent: ExtractedEntities) -> RetrievalContext:
        ctx = RetrievalContext()
        if ent.campaign_id:
            c = self.repo.campaign_by_ext(ent.campaign_id)
            ctx.resolutions.append(EntityResolution(kind="campaign", requested=ent.campaign_id, found=bool(c), source="campaigns",
                                                    display=f"{c.external_id} - {c.name}" if c else None))
        if ent.publisher_id:
            p = self.repo.publisher_by_ext(ent.publisher_id)
            ctx.resolutions.append(EntityResolution(kind="publisher", requested=ent.publisher_id, found=bool(p), source="publishers",
                                                    display=f"{p.external_id} - {p.name}" if p else None))
        if ent.advertiser_id:
            a = self.repo.advertiser_by_ext(ent.advertiser_id)
            ctx.resolutions.append(EntityResolution(kind="advertiser", requested=ent.advertiser_id, found=bool(a), source="advertisers",
                                                    display=f"{a.external_id} - {a.name}" if a else None))
        if ent.click_id:
            k = self.repo.get_click(ent.click_id)
            ctx.resolutions.append(EntityResolution(kind="click", requested=ent.click_id, found=bool(k), source="clicks",
                                                    display=f"{k.click_id} @ {k.clicked_at:%Y-%m-%d %H:%M} UTC" if k else None))
        end = self.repo.data_end()
        ctx.data_window = {"latest_click_at": end.isoformat() if end else None}
        return ctx
