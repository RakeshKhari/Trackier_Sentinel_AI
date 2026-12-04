"""Persistence of investigations + evidence (investigation history and audit trail)."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import Principal
from app.models.entities import Investigation, InvestigationEvidence, utcnow
from app.schemas.investigation import InvestigationResult


def save_investigation(db: Session, principal: Principal, query: str, result: InvestigationResult,
                       conversation_id: str | None = None) -> InvestigationResult:
    ent = result.entities
    entity_type, entity_id = next(((k, v) for k, v in (("click", ent.click_id), ("transaction", ent.transaction_id), ("campaign", ent.campaign_id),
                                                         ("publisher", ent.publisher_id), ("advertiser", ent.advertiser_id)) if v), (None, None))
    inv = Investigation(tenant_id=principal.tenant_id, user_id=principal.user_id, conversation_id=conversation_id, query=query[:2000],
                        intent=result.intent, workflow=result.workflow, entity_type=entity_type, entity_id=entity_id,
                        title=result.title[:300], summary=result.summary, severity=result.severity, confidence=result.confidence,
                        ai_source=result.ai.source if result.ai else "demo", result={}, created_at=utcnow())
    db.add(inv)
    db.flush()
    result.id = inv.id
    result.conversation_id = conversation_id
    result.created_at = inv.created_at
    inv.result = result.model_dump(mode="json")
    for e in result.evidence[:100]:
        db.add(InvestigationEvidence(investigation_id=inv.id, tenant_id=principal.tenant_id, source=e.source, reference=e.reference[:128],
                                     kind=e.kind, label=e.label[:300], data=e.model_dump(mode="json")["data"], observed_at=e.observed_at))
    db.commit()
    return result


def list_investigations(db: Session, tenant_id: int, *, page: int, page_size: int, intent: str | None = None, severity: str | None = None,
                        q: str | None = None, conversation_id: str | None = None) -> tuple[list[Investigation], int]:
    stmt = select(Investigation).where(Investigation.tenant_id == tenant_id)
    if intent:
        stmt = stmt.where(Investigation.intent == intent)
    if severity:
        stmt = stmt.where(Investigation.severity == severity)
    if conversation_id:
        stmt = stmt.where(Investigation.conversation_id == conversation_id)
    if q:
        like = f"%{q[:100]}%"
        stmt = stmt.where(Investigation.query.ilike(like) | Investigation.title.ilike(like) | Investigation.entity_id.ilike(like))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = Investigation.created_at.asc() if conversation_id else Investigation.created_at.desc()
    rows = list(db.scalars(stmt.order_by(order).offset((page - 1) * page_size).limit(page_size)))
    return rows, total


def get_investigation(db: Session, tenant_id: int, inv_id: str) -> Investigation | None:
    inv = db.get(Investigation, inv_id)
    return inv if inv and inv.tenant_id == tenant_id else None
