"""Health, auth, dashboard, AI chat, settings and audit endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.agents.orchestrator import Orchestrator
from app.core.config import get_settings
from app.core.rate_limit import rate_limit
from app.core.security import DUMMY_HASH, Principal, create_token, require_admin, require_analyst, require_viewer, verify_password
from app.core.data_source import get_data_source
from app.core.tenant_settings import TenantThresholds, get_thresholds, save_thresholds
from app.database.session import get_db
from app.models.entities import Advertiser, AuditLog, Publisher, Tenant, User
from app.schemas.requests import ChatRequest, LoginRequest, LoginResponse, Page, UserOut
from app.services.audit import audit
from app.services.claude_service import get_claude_service
from app.services.dashboard import overview
from app.integrations.snitch import push_to_snitch

router = APIRouter()
VERSION = "1.0.0"


@router.get("/health", tags=["system"])
def health(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    s = get_settings()
    return {"status": "ok" if db_ok else "degraded", "version": VERSION, "database": "ok" if db_ok else "unavailable",
            "ai_mode": s.effective_ai_mode, "claude_model": s.claude_model if s.effective_ai_mode == "claude" else None}


@router.post("/auth/login", response_model=LoginResponse, tags=["auth"], dependencies=[Depends(rate_limit("login"))])
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> LoginResponse:
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)  # always run PBKDF2
    if not user or not user.is_active or not ok:
        audit(db, "auth.login", resource=body.email[:120], outcome="failure", request=request, tenant_id=user.tenant_id if user else None)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token, exp = create_token(user)
    tenant = db.get(Tenant, user.tenant_id)
    audit(db, "auth.login", Principal(user.id, user.tenant_id, user.role, user.email, user.full_name), resource=user.email, request=request)
    return LoginResponse(access_token=token, expires_at=exp, user=UserOut(id=user.id, email=user.email, full_name=user.full_name, role=user.role,
                                                                          tenant_id=user.tenant_id, tenant_name=tenant.name if tenant else ""))


@router.get("/auth/me", response_model=UserOut, tags=["auth"])
def me(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> UserOut:
    tenant = db.get(Tenant, p.tenant_id)
    return UserOut(id=p.user_id, email=p.email, full_name=p.full_name, role=p.role, tenant_id=p.tenant_id, tenant_name=tenant.name if tenant else "")


@router.get("/dashboard/overview", tags=["dashboard"], dependencies=[Depends(rate_limit("default"))])
def dashboard_overview(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    return overview(db, p.tenant_id)


@router.post("/snitch/push", tags=["snitch"], dependencies=[Depends(rate_limit("default"))])
def snitch_push(request: Request, only_new: bool = Query(True), p: Principal = Depends(require_analyst), db: Session = Depends(get_db)) -> dict:
    """Sends current high/critical findings to Snitch, which phones the account owner."""
    result = push_to_snitch(db, p.tenant_id, only_new=only_new)
    audit(db, "snitch.push", p, resource=f"tenant:{p.tenant_id}", details=result, request=request)
    return result


@router.get("/data-source", tags=["system"])
def data_source(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    ds = get_data_source(db, p.tenant_id)
    return ds.model_dump() | {"label": ds.label, "display": ds.display}


_sync_lock = __import__("threading").Lock()


@router.get("/integrations/trackier/status", tags=["integrations"])
def trackier_status(p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    tenant = db.get(Tenant, p.tenant_id)
    ds = get_data_source(db, p.tenant_id)
    return {"api_key_configured": bool(s.trackier_api_key), "api_base": s.trackier_api_base, "network": ds.network or s.trackier_network,
            "tenant_is_trackier": ds.type == "trackier", "data_source": ds.model_dump() | {"display": ds.display},
            "sync": (tenant.settings or {}).get("trackier_sync") if tenant else None, "sync_running": _sync_lock.locked(),
            "read_only": True, "note": "Read-only import via Trackier Admin API v2 (GET allow-list). Nothing is written to Trackier."}


@router.post("/integrations/trackier/sync", tags=["integrations"], status_code=202)
def trackier_sync(request: Request, days: int = Query(7, ge=1, le=31), p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    ds = get_data_source(db, p.tenant_id)
    if ds.type != "trackier":
        raise HTTPException(status_code=409, detail="This tenant holds synthetic demo data; Trackier imports run only into a Trackier tenant (scripts/trackier_sync.py creates it).")
    if not s.trackier_api_key:
        raise HTTPException(status_code=409, detail="TRACKIER_API_KEY is not configured on the server.")
    if not _sync_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A sync is already running.")
    tenant_id, network = p.tenant_id, ds.network or s.trackier_network

    def _run():
        from app.database.session import SessionLocal
        from app.integrations.trackier.client import TrackierAPIError, TrackierClient
        from app.integrations.trackier.importer import import_network

        db2 = SessionLocal()
        client = TrackierClient(s.trackier_api_key, s.trackier_api_base)
        try:
            import_network(db2, client, tenant_id, network, days=days)
        except TrackierAPIError as exc:
            cur = get_data_source(db2, tenant_id)
            cur.last_sync_status = f"failed: {exc}"[:200]
            from app.core.data_source import set_data_source
            set_data_source(db2, tenant_id, cur)
        finally:
            client.close()
            db2.close()
            _sync_lock.release()

    __import__("threading").Thread(target=_run, daemon=True).start()
    audit(db, "integration.trackier.sync", p, resource=network, details={"days": days}, request=request)
    return {"status": "started", "network": network, "days": days}


@router.get("/ai/status", tags=["ai"])
def ai_status(p: Principal = Depends(require_viewer)) -> dict:
    s = get_settings()
    mode = s.effective_ai_mode
    return {"mode": mode, "configured_mode": s.ai_mode, "provider": "Anthropic Claude", "model": s.claude_model if mode == "claude" else None,
            "effort": s.claude_effort if mode == "claude" else None,
            "note": "Claude interprets deterministic evidence; all calculations and record matching are done in Python." if mode == "claude"
            else "Demo mode: no ANTHROPIC_API_KEY configured. Explanations come from deterministic rules and templates, not an LLM."}


@router.post("/ai/chat", tags=["ai"], dependencies=[Depends(rate_limit("ai"))])
def ai_chat(body: ChatRequest, request: Request, p: Principal = Depends(require_analyst), db: Session = Depends(get_db)) -> dict:
    import uuid

    conv = body.conversation_id or uuid.uuid4().hex
    orch = Orchestrator(db, p)
    result, intent = orch.chat(body.message, {"campaign_id": body.campaign_id, "publisher_id": body.publisher_id, "click_id": body.click_id}, conv)
    audit(db, "ai.chat", p, resource=f"investigation:{result.id}", details={"intent": intent.intent, "workflow": intent.workflow,
                                                                           "ai_source": result.ai.source if result.ai else None}, request=request)
    return {"conversation_id": conv, "intent": intent.model_dump(), "investigation": result.model_dump(mode="json")}


@router.get("/ai/suggestions", tags=["ai"])
def ai_suggestions(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    """Suggested questions derived from THIS tenant's data (no hardcoded demo IDs)."""
    from app.services.suggestions import tenant_suggestions

    return tenant_suggestions(db, p.tenant_id)


@router.get("/settings", tags=["settings"])
def get_settings_route(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    claude = get_claude_service()
    return {"thresholds": get_thresholds(db, p.tenant_id).model_dump(),
            "ai": {"mode": s.effective_ai_mode, "configured_mode": s.ai_mode, "model": s.claude_model, "effort": s.claude_effort,
                   "api_key_configured": bool(s.anthropic_api_key), "enabled": claude.enabled},
            "security": {"rate_limit_default_per_minute": s.rate_limit_default_per_minute, "rate_limit_ai_per_minute": s.rate_limit_ai_per_minute,
                         "max_upload_bytes": s.max_upload_bytes, "token_ttl_minutes": s.token_ttl_minutes},
            "qa": {"base_url": s.qa_base_url, "api_base_url": s.qa_api_base_url, "staging_configured": bool(s.qa_staging_base_url)},
            "data_origin": get_data_source(db, p.tenant_id).label,
            "data_source": get_data_source(db, p.tenant_id).model_dump() | {"display": get_data_source(db, p.tenant_id).display}}


@router.put("/settings/thresholds", tags=["settings"])
def put_thresholds(body: TenantThresholds, request: Request, p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    saved = save_thresholds(db, p.tenant_id, body)
    audit(db, "settings.thresholds.update", p, resource="tenant_thresholds", details=saved.model_dump(), request=request)
    return saved.model_dump()


@router.get("/audit-logs", tags=["settings"])
def audit_logs(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200), action: str | None = Query(None, max_length=64),
               p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> Page[dict]:
    stmt = select(AuditLog).where(AuditLog.tenant_id == p.tenant_id)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
    users = {u.id: u.email for u in db.scalars(select(User).where(User.tenant_id == p.tenant_id))}
    return Page(items=[{"id": r.id, "action": r.action, "resource": r.resource, "outcome": r.outcome, "user": users.get(r.user_id),
                        "details": r.details, "ip": r.ip, "created_at": r.created_at.isoformat()} for r in rows], total=total, page=page, page_size=page_size)


@router.get("/publishers", tags=["reference"])
def publishers(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> list[dict]:
    return [{"publisher_id": x.external_id, "name": x.name} for x in db.scalars(select(Publisher).where(Publisher.tenant_id == p.tenant_id).order_by(Publisher.external_id))]


@router.get("/advertisers", tags=["reference"])
def advertisers(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> list[dict]:
    return [{"advertiser_id": x.external_id, "name": x.name, "postback_profile_id": x.postback_profile_id, "txn_uniqueness_scope": x.txn_uniqueness_scope,
             "security_token": x.security_token_masked} for x in db.scalars(select(Advertiser).where(Advertiser.tenant_id == p.tenant_id).order_by(Advertiser.external_id))]
