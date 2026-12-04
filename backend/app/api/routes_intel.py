"""Attribution, postbacks, campaigns, traffic, reconciliation, investigations and QA endpoints."""
from __future__ import annotations

import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.orchestrator import Orchestrator
from app.agents.specialists import (
    CampaignAnalyticsAgent,
    PostbackValidationAgent,
    campaign_investigation,
    traffic_to_investigation,
    validation_to_investigation,
)
from app.analytics.campaign_health import evaluate_all
from app.core.config import PROJECT_ROOT, get_settings
from app.core.masking import csv_safe, mask_url
from app.core.rate_limit import rate_limit
from app.core.security import Principal, require_admin, require_analyst, require_viewer
from app.core.data_source import get_data_source
from app.core.tenant_settings import get_thresholds
from app.database.session import get_db
from app.models.entities import Click, Conversion, PostbackProfile, ReconciliationRun, TestExecution, utcnow
from app.repositories.tracking import TrackingRepository
from app.schemas.requests import AttributionRequest, Page, PostbackValidateRequest, ProfileIn, QARunRequest, TrafficRequest
from app.services import qa_guardian
from app.services.attribution import AttributionEngine
from app.services.audit import audit
from app.services.dashboard import refresh_tenant_anomalies
from app.services.investigations import get_investigation, list_investigations
from app.services.reconciliation import CSVValidationError, build_sample_datasets, parse_csv, reconcile, rows_from_dicts

router = APIRouter()


# ------------------------------------------------------------------ attribution
@router.post("/attribution/investigate", tags=["attribution"], dependencies=[Depends(rate_limit("ai"))])
def attribution_investigate(body: AttributionRequest, request: Request, p: Principal = Depends(require_analyst), db: Session = Depends(get_db)) -> dict:
    repo = TrackingRepository(db, p.tenant_id)
    eng = AttributionEngine(repo, get_thresholds(db, p.tenant_id))
    if body.click_id:
        res, q = eng.investigate_click(body.click_id), f"Investigate click {body.click_id.upper()}"
    elif body.transaction_id:
        res, q = eng.investigate_transaction(body.transaction_id), f"Investigate transaction {body.transaction_id}"
    elif body.campaign_id or body.publisher_id:
        res = eng.investigate_missing_conversions(body.campaign_id, body.publisher_id)
        q = f"Missing conversions for {body.campaign_id or ''} {body.publisher_id or ''}".strip()
    else:
        raise HTTPException(status_code=422, detail="Provide click_id, transaction_id, campaign_id or publisher_id")
    out = Orchestrator(db, p).run_and_save(q, res)
    audit(db, "attribution.investigate", p, resource=f"investigation:{out.id}", details=body.model_dump(exclude_none=True), request=request)
    return out.model_dump(mode="json")


@router.get("/attribution/clicks", tags=["attribution"])
def search_clicks(campaign_id: str | None = Query(None, max_length=32), publisher_id: str | None = Query(None, max_length=32),
                  click_id: str | None = Query(None, max_length=64), start: datetime | None = None, end: datetime | None = None,
                  outcome: str | None = Query(None, pattern="^(converted|rejected_postback|no_conversion)$"),
                  page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                  p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> Page[dict]:
    repo = TrackingRepository(db, p.tenant_id)
    stmt = select(Click).where(Click.tenant_id == p.tenant_id)
    if campaign_id:
        c = repo.campaign_by_ext(campaign_id)
        stmt = stmt.where(Click.campaign_id == (c.id if c else -1))
    if publisher_id:
        pb = repo.publisher_by_ext(publisher_id)
        stmt = stmt.where(Click.publisher_id == (pb.id if pb else -1))
    if click_id:
        stmt = stmt.where(Click.click_id.like(f"{click_id.upper()}%"))
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start must be before end")
    if start:
        stmt = stmt.where(Click.clicked_at >= _utc(start))
    if end:
        stmt = stmt.where(Click.clicked_at <= _utc(end))
    converted = select(Conversion.click_id).where(Conversion.tenant_id == p.tenant_id, Conversion.click_id.is_not(None))
    from urllib.parse import parse_qsl

    candidates = {cid for pb in repo.postbacks(status="rejected") for cid in ([pb.click_id] if pb.click_id else [v for _, v in parse_qsl(pb.raw_query)])}
    rejected_ids = repo.click_exists_many(candidates)  # only values that really are recorded click IDs
    if outcome == "converted":
        stmt = stmt.where(Click.click_id.in_(converted))
    elif outcome == "rejected_postback":
        stmt = stmt.where(Click.click_id.in_(rejected_ids))
    elif outcome == "no_conversion":
        stmt = stmt.where(Click.click_id.not_in(converted), Click.click_id.not_in(rejected_ids))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # Scenario clicks (CLK1xx) first so demos are discoverable, then most recent
    rows = list(db.scalars(stmt.order_by(func.length(Click.click_id), Click.clicked_at.desc()).offset((page - 1) * page_size).limit(page_size)))
    conv_by_click = {c.click_id: c for c in db.scalars(select(Conversion).where(Conversion.tenant_id == p.tenant_id, Conversion.click_id.in_([r.click_id for r in rows])))}
    items = []
    for r in rows:
        conv = conv_by_click.get(r.click_id)
        items.append({"click_id": r.click_id, "campaign_id": repo.camp_ext(r.campaign_id), "publisher_id": repo.pub_ext(r.publisher_id),
                      "clicked_at": r.clicked_at.isoformat(), "country": r.country, "device": r.device,
                      "outcome": "converted" if conv else ("rejected_postback" if r.click_id in rejected_ids else "no_conversion"),
                      "conversion_status": conv.status if conv else None})
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get("/attribution/{click_id}", tags=["attribution"])
def attribution_get(click_id: str, p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    if not (2 <= len(click_id) <= 64 and click_id.replace("-", "").replace("_", "").isalnum()):
        raise HTTPException(status_code=422, detail="Invalid click ID format")
    eng = AttributionEngine(TrackingRepository(db, p.tenant_id), get_thresholds(db, p.tenant_id))
    return eng.investigate_click(click_id).model_dump(mode="json")


# ------------------------------------------------------------------ postbacks
@router.post("/postbacks/validate", tags=["postbacks"], dependencies=[Depends(rate_limit("ai"))])
def postback_validate(body: PostbackValidateRequest, request: Request, p: Principal = Depends(require_analyst), db: Session = Depends(get_db)) -> dict:
    repo = TrackingRepository(db, p.tenant_id)
    agent = PostbackValidationAgent(repo, get_thresholds(db, p.tenant_id))
    try:
        v = agent.validate(body.url, body.profile_id, body.advertiser_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    out = {"validation": v.model_dump(mode="json"), "investigation": None}
    if body.explain:
        inv = Orchestrator(db, p).run_and_save(f"Validate postback URL {mask_url(body.url)[:300]}", validation_to_investigation(v))
        out["investigation"] = inv.model_dump(mode="json")
    audit(db, "postback.validate", p, resource=v.profile_name or "no-profile", details={"valid": v.valid, "score": v.score, "url": v.url_masked[:300]}, request=request)
    return out


@router.get("/postbacks/failed", tags=["postbacks"])
def postbacks_failed(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    return AttributionEngine(TrackingRepository(db, p.tenant_id), get_thresholds(db, p.tenant_id)).failed_postbacks().model_dump(mode="json")


def _profile_out(x: PostbackProfile) -> dict:
    return {"id": x.id, "name": x.name, "integration_type": x.integration_type, "description": x.description, "macro_open": x.macro_open,
            "macro_close": x.macro_close, "require_https": x.require_https, "fields": x.fields, "is_example": x.is_example,
            "updated_at": x.updated_at.isoformat() if x.updated_at else None}


@router.get("/postbacks/profiles", tags=["postbacks"])
def list_profiles(p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> list[dict]:
    return [_profile_out(x) for x in TrackingRepository(db, p.tenant_id).profiles()]


@router.post("/postbacks/profiles", tags=["postbacks"], status_code=201)
def create_profile(body: ProfileIn, request: Request, p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    if db.scalar(select(PostbackProfile).where(PostbackProfile.tenant_id == p.tenant_id, PostbackProfile.name == body.name)):
        raise HTTPException(status_code=409, detail="A profile with this name already exists")
    prof = PostbackProfile(tenant_id=p.tenant_id, name=body.name, integration_type=body.integration_type, description=body.description,
                           macro_open=body.macro_open, macro_close=body.macro_close, require_https=body.require_https,
                           fields={k: v.model_dump() for k, v in body.fields.items()}, is_example=False, updated_at=utcnow())
    db.add(prof)
    db.commit()
    audit(db, "postback.profile.create", p, resource=f"profile:{prof.id}", request=request)
    return _profile_out(prof)


@router.put("/postbacks/profiles/{profile_id}", tags=["postbacks"])
def update_profile(profile_id: int, body: ProfileIn, request: Request, p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    prof = TrackingRepository(db, p.tenant_id).profile(profile_id)
    if not prof:
        raise HTTPException(status_code=404, detail="Profile not found")
    prof.name, prof.integration_type, prof.description = body.name, body.integration_type, body.description
    prof.macro_open, prof.macro_close, prof.require_https = body.macro_open, body.macro_close, body.require_https
    prof.fields = {k: v.model_dump() for k, v in body.fields.items()}
    prof.updated_at = utcnow()
    db.commit()
    audit(db, "postback.profile.update", p, resource=f"profile:{prof.id}", request=request)
    return _profile_out(prof)


# ------------------------------------------------------------------ campaigns
@router.get("/campaigns", tags=["campaigns"])
def campaigns(q: str | None = Query(None, max_length=100), status: str | None = Query(None, pattern="^(healthy|warning|critical|insufficient_data)$"),
              page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
              p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> Page[dict]:
    repo = TrackingRepository(db, p.tenant_id)
    all_h = evaluate_all(repo, get_thresholds(db, p.tenant_id))
    if q:
        ql = q.lower()
        all_h = [h for h in all_h if ql in h.campaign_id.lower() or ql in h.name.lower() or ql in h.advertiser_name.lower()]
    if status:
        all_h = [h for h in all_h if h.status == status]
    items = [{"campaign_id": h.campaign_id, "name": h.name, "advertiser_id": h.advertiser_id, "advertiser_name": h.advertiser_name,
              "payout_model": h.payout_model, "status": h.status, "health_score": h.health_score, "clicks": h.totals["clicks"],
              "conversions": h.totals["conversions"], "cvr_pct": h.totals["cvr_pct"], "recent_cvr_pct": h.recent["cvr_pct"],
              "baseline_cvr_pct": h.baseline["cvr_pct"], "revenue": h.totals["revenue"], "payout": h.totals["payout"],
              "anomaly_count": len(h.anomalies), "top_anomaly": h.anomalies[0].title if h.anomalies else None} for h in all_h]
    return Page(items=items[(page - 1) * page_size: page * page_size], total=len(items), page=page, page_size=page_size)


@router.get("/campaigns/{campaign_id}/health", tags=["campaigns"])
def campaign_health(campaign_id: str, p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    repo = TrackingRepository(db, p.tenant_id)
    h = CampaignAnalyticsAgent(repo, get_thresholds(db, p.tenant_id)).health(campaign_id[:32])
    if not h:
        raise HTTPException(status_code=404, detail="Campaign not found")
    out = h.model_dump(mode="json")
    out["assigned_publishers"] = repo.assigned_publishers(repo.campaign_by_ext(campaign_id).id)
    return out


@router.post("/campaigns/{campaign_id}/investigate", tags=["campaigns"], dependencies=[Depends(rate_limit("ai"))])
def campaign_investigate(campaign_id: str, request: Request, p: Principal = Depends(require_analyst), db: Session = Depends(get_db)) -> dict:
    repo = TrackingRepository(db, p.tenant_id)
    t = get_thresholds(db, p.tenant_id)
    h = CampaignAnalyticsAgent(repo, t).health(campaign_id[:32])
    if not h:
        raise HTTPException(status_code=404, detail="Campaign not found")
    res = campaign_investigation(repo, t, h)
    out = Orchestrator(db, p).run_and_save(f"Investigate campaign health {h.campaign_id}", res)
    refresh_tenant_anomalies(db, p.tenant_id)
    audit(db, "campaign.investigate", p, resource=f"investigation:{out.id}", request=request)
    return out.model_dump(mode="json")


# ------------------------------------------------------------------ traffic
@router.get("/traffic/report", tags=["traffic"])
def traffic_report(campaign_id: str | None = Query(None, max_length=32), publisher_id: str | None = Query(None, max_length=32),
                   start: datetime | None = None, end: datetime | None = None,
                   p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    """Read-only traffic report (no persistence) - viewers can see it; POST /traffic/analyze records an investigation."""
    from app.analytics.traffic import analyze_traffic

    try:
        return analyze_traffic(TrackingRepository(db, p.tenant_id), get_thresholds(db, p.tenant_id), campaign_id, publisher_id,
                               _utc(start), _utc(end)).model_dump(mode="json")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


def _utc(dt: datetime | None) -> datetime | None:
    from datetime import timezone

    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


@router.post("/traffic/analyze", tags=["traffic"], dependencies=[Depends(rate_limit("ai"))])
def traffic_analyze(body: TrafficRequest, request: Request, p: Principal = Depends(require_analyst), db: Session = Depends(get_db)) -> dict:
    repo = TrackingRepository(db, p.tenant_id)
    agent = CampaignAnalyticsAgent(repo, get_thresholds(db, p.tenant_id))
    from app.analytics.traffic import analyze_traffic

    try:
        report = analyze_traffic(repo, agent.t, body.campaign_id, body.publisher_id, _utc(body.start), _utc(body.end))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    inv = Orchestrator(db, p).run_and_save("Traffic anomaly analysis " + " ".join(x for x in (body.campaign_id, body.publisher_id) if x),
                                           traffic_to_investigation(report))
    refresh_tenant_anomalies(db, p.tenant_id)
    audit(db, "traffic.analyze", p, resource=f"investigation:{inv.id}", details=body.model_dump(mode="json", exclude_none=True), request=request)
    return {"report": report.model_dump(mode="json"), "investigation": inv.model_dump(mode="json")}


# ------------------------------------------------------------------ reconciliation
async def _read_upload(f: UploadFile, max_bytes: int) -> bytes:
    name = (f.filename or "").lower()
    if not name.endswith(".csv"):
        raise HTTPException(status_code=415, detail=f"{f.filename}: only .csv files are accepted")
    if f.content_type not in (None, "", "text/csv", "application/vnd.ms-excel", "application/csv", "text/plain", "application/octet-stream"):
        raise HTTPException(status_code=415, detail=f"{f.filename}: unsupported content type")
    data = await f.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"{f.filename}: file exceeds {max_bytes // 1024} KB limit")
    if not data:
        raise HTTPException(status_code=422, detail=f"{f.filename}: file is empty")
    return data


@router.post("/reconciliation/run", tags=["reconciliation"], dependencies=[Depends(rate_limit("ai"))])
async def reconciliation_run(request: Request, use_sample: bool = Form(False), advertiser_file: UploadFile | None = File(None),
                             platform_file: UploadFile | None = File(None), p: Principal = Depends(require_analyst), db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    repo = TrackingRepository(db, p.tenant_id)
    t = get_thresholds(db, p.tenant_id)
    sample_adv, sample_plat = None, None
    if use_sample or not advertiser_file or not platform_file:
        if not use_sample and (advertiser_file or platform_file):
            raise HTTPException(status_code=422, detail="Upload both advertiser and platform CSV files, or use the sample datasets.")
        if not use_sample:
            raise HTTPException(status_code=422, detail="Upload both CSV files or set use_sample=true.")
        sample_adv, sample_plat = build_sample_datasets(db, p.tenant_id)
        if not sample_adv or not sample_plat:
            raise HTTPException(status_code=422, detail="No data available to build sample datasets for this tenant.")
    try:
        if sample_adv is not None:
            adv_rows, plat_rows = rows_from_dicts(sample_adv, "advertiser"), rows_from_dicts(sample_plat, "platform")
            src, an, pn = "sample", "advertiser_conversions.csv (synthetic sample)", "platform_conversions.csv (synthetic sample)"
        else:
            adv_rows = parse_csv(await _read_upload(advertiser_file, s.max_upload_bytes), "advertiser", s.max_csv_rows)
            plat_rows = parse_csv(await _read_upload(platform_file, s.max_upload_bytes), "platform", s.max_csv_rows)
            src, an, pn = "upload", (advertiser_file.filename or "")[:200], (platform_file.filename or "")[:200]
    except CSVValidationError as exc:
        audit(db, "reconciliation.run", p, outcome="failure", details={"errors": exc.errors[:5]}, request=request)
        raise HTTPException(status_code=422, detail={"message": "CSV validation failed", "errors": exc.errors}) from None
    res = reconcile(adv_rows, plat_rows, repo, t)
    run = ReconciliationRun(tenant_id=p.tenant_id, user_id=p.user_id, source=src, advertiser_filename=an, platform_filename=pn,
                            summary=res.summary, items=[i.model_dump(mode="json") for i in res.items], created_at=utcnow())
    db.add(run)
    db.commit()
    inv = Orchestrator(db, p)._reconciliation_summary()
    inv = Orchestrator(db, p).run_and_save(f"Reconciliation run {run.id[:8]}", inv)
    audit(db, "reconciliation.run", p, resource=f"reconciliation:{run.id}", details={"source": src, "discrepancy": res.summary["discrepancy"]}, request=request)
    return {"id": run.id, "source": src, "advertiser_filename": an, "platform_filename": pn, "created_at": run.created_at.isoformat(),
            "summary": res.summary, "items": run.items, "investigation": inv.model_dump(mode="json")}


@router.get("/reconciliation", tags=["reconciliation"])
def reconciliation_list(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), p: Principal = Depends(require_viewer),
                        db: Session = Depends(get_db)) -> Page[dict]:
    stmt = select(ReconciliationRun).where(ReconciliationRun.tenant_id == p.tenant_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(ReconciliationRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
    return Page(items=[{"id": r.id, "source": r.source, "created_at": r.created_at.isoformat(), "advertiser_filename": r.advertiser_filename,
                        "platform_filename": r.platform_filename, "discrepancy": r.summary.get("discrepancy"),
                        "advertiser_unique_transactions": r.summary.get("advertiser_unique_transactions")} for r in rows], total=total, page=page, page_size=page_size)


SAMPLE_FILES = {"advertiser": "advertiser_conversions.csv", "platform": "platform_conversions.csv"}


@router.get("/reconciliation/samples/{kind}", tags=["reconciliation"])
def reconciliation_sample(kind: str, p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> StreamingResponse:
    if kind not in SAMPLE_FILES:
        raise HTTPException(status_code=404, detail="Unknown sample")
    adv, plat = build_sample_datasets(db, p.tenant_id)
    rows = adv if kind == "advertiser" else plat
    if not rows:
        raise HTTPException(status_code=404, detail="No sample data for this tenant")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    for r in rows:
        w.writerow({k: csv_safe(v) for k, v in r.items()})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{SAMPLE_FILES[kind]}"'})


def _get_run(db: Session, p: Principal, run_id: str) -> ReconciliationRun:
    run = db.get(ReconciliationRun, run_id[:32])
    if not run or run.tenant_id != p.tenant_id:
        raise HTTPException(status_code=404, detail="Reconciliation run not found")
    return run


@router.get("/reconciliation/{run_id}", tags=["reconciliation"])
def reconciliation_get(run_id: str, category: str | None = Query(None, max_length=40), p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    run = _get_run(db, p, run_id)
    items = [i for i in run.items if not category or i["category"] == category]
    return {"id": run.id, "source": run.source, "advertiser_filename": run.advertiser_filename, "platform_filename": run.platform_filename,
            "created_at": run.created_at.isoformat(), "summary": run.summary, "items": items}


@router.get("/reconciliation/{run_id}/report.csv", tags=["reconciliation"])
def reconciliation_report(run_id: str, p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> StreamingResponse:
    run = _get_run(db, p, run_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"# Trackier Sentinel AI reconciliation report ({get_data_source(db, p.tenant_id).display})", run.id, run.created_at.isoformat()])
    w.writerow(["section", "key", "label", "count"])
    for b in run.summary["breakdown"]:
        w.writerow(["discrepancy_breakdown", b["key"], b["label"], b["count"]])
    for f in run.summary["findings"]:
        w.writerow(["finding", f["key"], f["label"], f["count"]])
    w.writerow([])
    w.writerow(["transaction_id", "category", "label", "kind", "detail", "adv_click_id", "adv_campaign", "adv_publisher", "adv_status", "adv_revenue",
                "adv_payout", "plat_conversion_id", "plat_campaign", "plat_publisher", "plat_status", "plat_revenue", "plat_payout"])
    for i in run.items:
        a, pl = i.get("advertiser") or {}, i.get("platform") or {}
        w.writerow([csv_safe(x) for x in (i["transaction_id"], i["category"], i["label"], i["kind"], i["detail"], a.get("click_id"), a.get("campaign_id"),
                                          a.get("publisher_id"), a.get("status"), a.get("revenue"), a.get("payout"), pl.get("conversion_id"),
                                          pl.get("campaign_id"), pl.get("publisher_id"), pl.get("status"), pl.get("revenue"), pl.get("payout"))])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="reconciliation_{run.id[:8]}.csv"'})


# ------------------------------------------------------------------ investigations
@router.get("/investigations", tags=["investigations"])
def investigations(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), intent: str | None = Query(None, max_length=48),
                   severity: str | None = Query(None, pattern="^(info|low|medium|high|critical)$"), q: str | None = Query(None, max_length=100),
                   conversation_id: str | None = Query(None, pattern=r"^[a-f0-9]{32}$"),
                   p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> Page[dict]:
    rows, total = list_investigations(db, p.tenant_id, page=page, page_size=page_size, intent=intent, severity=severity, q=q, conversation_id=conversation_id)
    return Page(items=[{"id": r.id, "query": r.query, "intent": r.intent, "workflow": r.workflow, "title": r.title, "summary": r.summary,
                        "severity": r.severity, "confidence": r.confidence, "ai_source": r.ai_source, "entity_type": r.entity_type,
                        "entity_id": r.entity_id, "conversation_id": r.conversation_id, "created_at": r.created_at.isoformat(),
                        **({"result": r.result} if conversation_id else {})} for r in rows],
                total=total, page=page, page_size=page_size)


@router.get("/investigations/{investigation_id}", tags=["investigations"])
def investigation_detail(investigation_id: str, p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> dict:
    inv = get_investigation(db, p.tenant_id, investigation_id[:32])
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return {**inv.result, "query": inv.query, "id": inv.id}


# ------------------------------------------------------------------ QA Release Guardian
@router.get("/qa/suites", tags=["qa"])
def qa_suites(p: Principal = Depends(require_viewer)) -> list[dict]:
    s = get_settings()
    return [{"key": k, **v, "target": (s.qa_staging_base_url or "not configured") if k == "trackier_workflows_staging" else
             (s.qa_base_url if v["kind"] == "ui" else s.qa_api_base_url)} for k, v in qa_guardian.SUITES.items()]


@router.post("/qa/run", tags=["qa"], status_code=202)
def qa_run(body: QARunRequest, request: Request, p: Principal = Depends(require_analyst)) -> dict:
    try:
        run_id = qa_guardian.start_run(p.tenant_id, body.suite, p.email)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    from app.database.session import SessionLocal

    db = SessionLocal()
    try:
        audit(db, "qa.run", p, resource=f"qa_run:{run_id}", details={"suite": body.suite}, request=request)
    finally:
        db.close()
    return {"run_id": run_id, "status": "running"}


@router.get("/qa/executions", tags=["qa"])
def qa_executions(run_id: str | None = Query(None, pattern=r"^[a-f0-9]{32}$"), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200),
                  p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> Page[dict]:
    stmt = select(TestExecution).where(TestExecution.tenant_id == p.tenant_id)
    stmt = stmt.where(TestExecution.run_id == run_id, TestExecution.test_name != "(suite run)") if run_id else stmt.where(TestExecution.test_name == "(suite run)")
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(TestExecution.started_at.desc(), TestExecution.id).offset((page - 1) * page_size).limit(page_size))
    return Page(items=[{"id": r.id, "run_id": r.run_id, "suite": r.suite, "suite_name": qa_guardian.SUITES.get(r.suite, {}).get("name", r.suite),
                        "test_name": r.test_name, "status": r.status, "duration_ms": r.duration_ms, "classification": r.classification,
                        "error_message": r.error_message, "stack_trace": r.stack_trace, "explanation": r.explanation, "artifacts": r.artifacts,
                        "started_at": r.started_at.isoformat(), "finished_at": r.finished_at.isoformat() if r.finished_at else None}
                       for r in rows], total=total, page=page, page_size=page_size)


ARTIFACT_ROOT = (PROJECT_ROOT / "automation" / "artifacts").resolve()


@router.get("/qa/artifacts/{run_id}/{kind}/{name}", tags=["qa"])
def qa_artifact(run_id: str, kind: str, name: str, p: Principal = Depends(require_viewer), db: Session = Depends(get_db)) -> FileResponse:
    if kind not in ("screenshots", "browser_logs") or not run_id.isalnum() or len(run_id) != 32:
        raise HTTPException(status_code=404, detail="Not found")
    owner = db.scalar(select(TestExecution.tenant_id).where(TestExecution.run_id == run_id).limit(1))
    if owner != p.tenant_id:
        raise HTTPException(status_code=404, detail="Not found")
    path = (ARTIFACT_ROOT / run_id / kind / name).resolve()
    if ARTIFACT_ROOT not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path)

