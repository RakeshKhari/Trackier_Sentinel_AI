"""Audit trail writer."""
from __future__ import annotations

import logging

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.security import Principal
from app.models.entities import AuditLog

log = logging.getLogger("sentinel.audit")


def audit(
    db: Session,
    action: str,
    principal: Principal | None = None,
    resource: str | None = None,
    details: dict | None = None,
    request: Request | None = None,
    outcome: str = "success",
    tenant_id: int | None = None,
) -> None:
    entry = AuditLog(
        tenant_id=principal.tenant_id if principal else tenant_id,
        user_id=principal.user_id if principal else None,
        action=action,
        resource=resource,
        outcome=outcome,
        details=details or {},
        ip=request.client.host if request and request.client else None,
    )
    db.add(entry)
    db.commit()
    log.info("audit action=%s resource=%s outcome=%s tenant=%s", action, resource, outcome, entry.tenant_id)
