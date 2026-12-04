"""Trackier Sentinel AI - FastAPI application entry point."""
from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes_core import VERSION
from app.api.routes_core import router as core_router
from app.api.routes_intel import router as intel_router
from app.core.config import get_settings
from app.core.logging_config import configure_logging
from app.database.session import SessionLocal, init_db

configure_logging()
log = logging.getLogger("sentinel")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    settings = get_settings()
    if settings.auto_seed:
        from app.database.seed import export_demo_csvs, is_seeded, seed

        db = SessionLocal()
        try:
            if not is_seeded(db):
                log.info("Empty database detected - seeding deterministic synthetic demo data")
                seed(db)
                export_demo_csvs(db)
        finally:
            db.close()
    _startup_housekeeping()
    log.info("Trackier Sentinel AI started (ai_mode=%s)", settings.effective_ai_mode)
    snitch_task = asyncio.create_task(_push_to_snitch_forever()) if settings.snitch_auto_push and settings.snitch_webhook_url else None
    yield
    if snitch_task:
        snitch_task.cancel()


async def _push_to_snitch_forever() -> None:
    """SNITCH_AUTO_PUSH=true: every few minutes, new findings of every tenant go to Snitch."""
    from sqlalchemy import select

    from app.integrations.snitch import push_to_snitch
    from app.models.entities import Tenant

    def push_all_tenants() -> None:
        db = SessionLocal()
        try:
            for tid in db.scalars(select(Tenant.id)):
                push_to_snitch(db, tid)
        finally:
            db.close()

    while True:
        try:
            await asyncio.to_thread(push_all_tenants)
        except Exception:  # noqa: BLE001 - a Snitch outage must never stop Sentinel
            log.exception("snitch push loop failed")
        await asyncio.sleep(get_settings().snitch_push_every_seconds)


def _startup_housekeeping() -> None:
    """Persist current anomaly detections per tenant and close QA runs interrupted by a restart."""
    from sqlalchemy import select

    from app.models.entities import Tenant, TestExecution, utcnow
    from app.services.dashboard import refresh_tenant_anomalies

    db = SessionLocal()
    try:
        for tid in db.scalars(select(Tenant.id)):
            try:
                refresh_tenant_anomalies(db, tid)
            except Exception:  # noqa: BLE001 - never block startup on analytics
                log.exception("anomaly refresh failed for tenant %s", tid)
        for run in db.scalars(select(TestExecution).where(TestExecution.status == "running")):
            run.status, run.finished_at = "error", utcnow()
            run.error_message = "Run interrupted (backend restarted before it finished)."
        db.commit()
    finally:
        db.close()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Trackier Sentinel AI API",
        version=VERSION,
        description="AI-native affiliate attribution, postback intelligence and campaign health platform. "
                    "All demo data is SYNTHETIC. Claude (Anthropic) is the only LLM provider.",
        lifespan=lifespan,
    )
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT"], allow_headers=["Authorization", "Content-Type"],
                       expose_headers=["Content-Disposition", "X-Request-ID"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        rid = request.headers.get("X-Request-ID", "")[:64] or uuid.uuid4().hex
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not request.url.path.startswith("/qa-reports"):
            response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError):
        # Do not echo raw input values back to the client
        errors = [{"field": ".".join(str(x) for x in e.get("loc", [])[1:]) or "body", "message": e.get("msg", "invalid")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": "Validation failed", "errors": errors[:20]})

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(_: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        rid = getattr(request.state, "request_id", "-")
        log.exception("unhandled error request_id=%s path=%s", rid, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error", "request_id": rid})

    app.include_router(core_router, prefix="/api/v1")
    app.include_router(intel_router, prefix="/api/v1")

    from app.services.qa_guardian import ARTIFACTS_DIR

    reports_root = ARTIFACTS_DIR.resolve()

    @app.get("/qa-reports/{run_id}/{path:path}", include_in_schema=False)
    def allure_report(run_id: str, path: str):
        """Serves generated Allure HTML reports (run IDs are unguessable 128-bit values; contains synthetic test data only)."""
        if len(run_id) != 32 or not run_id.isalnum():
            raise HTTPException(status_code=404)
        base = (reports_root / run_id / "allure-report").resolve()
        target = (base / (path or "index.html")).resolve()
        if base not in target.parents or not target.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(target)

    return app


app = create_app()

