"""Overview dashboard - every number is computed from the tenant's (synthetic or connected) data."""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.analytics.campaign_health import evaluate_all
from app.analytics.traffic import analyze_traffic
from app.core.data_source import get_data_source
from app.core.tenant_settings import get_thresholds
from app.models.entities import AdvertiserPostback, Anomaly, Click, Conversion, PublisherPostback, utcnow
from app.repositories.tracking import TrackingRepository
from app.services.attribution import AttributionEngine
from app.services.impact import business_impact

TRAFFIC_SEV = {"High-risk pattern": "high", "Requires investigation": "medium", "Unusual": "low"}
SEV_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}


def refresh_tenant_anomalies(db: Session, tenant_id: int) -> int:
    """Persist current detections. Called from write paths (startup, analyze/investigate POSTs) - never from GETs."""
    repo = TrackingRepository(db, tenant_id)
    t = get_thresholds(db, tenant_id)
    return refresh_anomalies(db, tenant_id, evaluate_all(repo, t), analyze_traffic(repo, t))


def refresh_anomalies(db: Session, tenant_id: int, health, traffic) -> int:
    """Replace the tenant's open anomalies with the latest deterministic detections (history kept in investigations)."""
    repo = TrackingRepository(db, tenant_id)
    db.execute(delete(Anomaly).where(Anomaly.tenant_id == tenant_id, Anomaly.status == "open"))
    n = 0
    for h in health:
        camp = repo.campaign_by_ext(h.campaign_id)
        for a in h.anomalies:
            db.add(Anomaly(tenant_id=tenant_id, campaign_id=camp.id if camp else None, source="campaign_health", anomaly_type=a.code,
                           severity=a.severity, metric=a.metric, baseline_value=a.baseline, observed_value=a.observed,
                           details={"title": a.title, "description": a.description, "first_observed": str(a.first_observed) if a.first_observed else None},
                           detected_at=utcnow()))
            n += 1
    for s in traffic.segments:
        if s.classification not in TRAFFIC_SEV:
            continue
        camp, pub = repo.campaign_by_ext(s.campaign_id), repo.publisher_by_ext(s.publisher_id)
        db.add(Anomaly(tenant_id=tenant_id, campaign_id=camp.id if camp else None, publisher_id=pub.id if pub else None, source="traffic",
                       anomaly_type="TRAFFIC_" + s.classification.upper().replace(" ", "_").replace("-", "_"), severity=TRAFFIC_SEV[s.classification],
                       metric="traffic_signals", observed_value=len(s.signals),
                       details={"signals": [x.model_dump() for x in s.signals], "explanation": s.explanation}, detected_at=utcnow()))
        n += 1
    db.commit()
    return n


def overview(db: Session, tenant_id: int) -> dict:
    repo = TrackingRepository(db, tenant_id)
    t = get_thresholds(db, tenant_id)
    health = evaluate_all(repo, t)
    traffic = analyze_traffic(repo, t)
    attr = AttributionEngine(repo, t)
    dups = attr.duplicate_scan()

    clicks = db.scalar(select(func.count()).select_from(Click).where(Click.tenant_id == tenant_id)) or 0
    convs = db.scalar(select(func.count()).select_from(Conversion).where(Conversion.tenant_id == tenant_id)) or 0
    rejected = list(db.execute(select(AdvertiserPostback.error_code, AdvertiserPostback.received_at)
                               .where(AdvertiserPostback.tenant_id == tenant_id, AdvertiserPostback.processing_status != "accepted")))
    pub_failed = db.scalar(select(func.count()).select_from(PublisherPostback).where(PublisherPostback.tenant_id == tenant_id, PublisherPostback.status != "success")) or 0
    apb_total = db.scalar(select(func.count()).select_from(AdvertiserPostback).where(AdvertiserPostback.tenant_id == tenant_id)) or 0
    ppb_total = db.scalar(select(func.count()).select_from(PublisherPostback).where(PublisherPostback.tenant_id == tenant_id)) or 0
    missing_alerts = sum(1 for code, _ in rejected if code in ("missing_click_id", "unknown_click_id"))
    needs_investigation = [h for h in health if h.status in ("warning", "critical")]
    scored = [h.health_score for h in health if h.health_score is not None]
    overall = round(sum(scored) / len(scored)) if scored else None  # insufficient-data campaigns are excluded

    daily: dict[str, dict] = defaultdict(lambda: {"clicks": 0, "conversions": 0, "adv_pb": 0, "adv_pb_failed": 0, "pub_pb": 0, "pub_pb_failed": 0,
                                                  "revenue": Decimal("0"), "payout": Decimal("0")})
    for m in repo.metrics():
        d = daily[m.day.isoformat()]
        d["clicks"] += m.clicks
        d["conversions"] += m.conversions
        d["adv_pb"] += m.adv_postbacks
        d["adv_pb_failed"] += m.adv_postbacks_failed
        d["pub_pb"] += m.pub_postbacks
        d["pub_pb_failed"] += m.pub_postbacks_failed
        d["revenue"] += Decimal(m.revenue)
        d["payout"] += Decimal(m.payout)
    flagged_clicks = {r["day"]: r["flagged_clicks"] for r in traffic.daily_clicks}
    series = []
    for day, d in sorted(daily.items()):
        series.append({
            "day": day, "clicks": d["clicks"], "conversions": d["conversions"],
            "cvr_pct": round(d["conversions"] / d["clicks"] * 100, 2) if d["clicks"] else None,
            "adv_postback_success_pct": round((d["adv_pb"] - d["adv_pb_failed"]) / d["adv_pb"] * 100, 2) if d["adv_pb"] else None,
            "pub_postback_success_pct": round((d["pub_pb"] - d["pub_pb_failed"]) / d["pub_pb"] * 100, 2) if d["pub_pb"] else None,
            "anomaly_signals": d["adv_pb_failed"] + d["pub_pb_failed"],
            "rejected_postbacks": d["adv_pb_failed"], "failed_publisher_postbacks": d["pub_pb_failed"],
            "flagged_traffic_clicks": flagged_clicks.get(day, 0),
            "revenue": float(d["revenue"]), "payout": float(d["payout"]),
        })
    sev = Counter()
    for h in health:
        for a in h.anomalies:
            sev[a.severity] += 1
    for s in traffic.segments:
        if s.classification in TRAFFIC_SEV:
            sev[TRAFFIC_SEV[s.classification]] += 1
    sev["high"] += len(dups.issues)
    for code, n in Counter(c for c, _ in rejected).items():
        sev["high" if n >= 3 else "medium"] += 1

    alerts = []
    for h in sorted(needs_investigation, key=lambda h: h.health_score if h.health_score is not None else 101):
        for a in h.anomalies[:2]:
            alerts.append({"type": "campaign", "severity": a.severity, "title": f"{h.campaign_id}: {a.title}", "detail": a.description,
                           "link": f"/campaigns?c={h.campaign_id}"})
    for s in traffic.segments:
        if s.classification in ("High-risk pattern", "Requires investigation"):
            alerts.append({"type": "traffic", "severity": TRAFFIC_SEV[s.classification], "title": f"{s.publisher_id} on {s.campaign_id}: {s.classification}",
                           "detail": s.explanation, "link": "/traffic"})
    for i in dups.issues:
        alerts.append({"type": "duplicate", "severity": "high", "title": i.title, "detail": i.description, "link": "/reconciliation"})

    end = repo.data_end()
    impact = business_impact(repo, t, health, traffic, dups.tables.get("duplicates", []))
    ds = get_data_source(db, tenant_id)
    impact["data_origin"] = ds.label
    impact["data_display"] = ds.display
    return {
        "impact": impact,
        "data_origin": ds.label,
        "data_source": ds.model_dump() | {"display": ds.display},
        "data_window": {"start": series[0]["day"] if series else None, "end": end.isoformat() if end else None},
        "kpis": {
            "campaigns_monitored": len(health), "clicks_analyzed": clicks, "conversions_analyzed": convs,
            "missing_conversion_alerts": missing_alerts, "postback_failures": len(rejected) + pub_failed,
            "advertiser_postbacks_rejected": len(rejected), "publisher_postbacks_failed": pub_failed,
            "duplicate_transactions": int(dups.metrics.get("duplicate_transactions", 0)),
            "campaigns_requiring_investigation": len(needs_investigation),
            "overall_tracking_health": overall,
            "advertiser_postback_success_pct": round((apb_total - len(rejected)) / apb_total * 100, 2) if apb_total else None,
            "publisher_postback_success_pct": round((ppb_total - pub_failed) / ppb_total * 100, 2) if ppb_total else None,
            "traffic_segments_flagged": sum(1 for s in traffic.segments if s.classification in TRAFFIC_SEV),
        },
        "series": series,
        "campaign_cvr": [{"campaign_id": h.campaign_id, "name": h.name, "cvr_pct": h.totals["cvr_pct"], "recent_cvr_pct": h.recent["cvr_pct"],
                          "baseline_cvr_pct": h.baseline["cvr_pct"], "status": h.status, "health_score": h.health_score} for h in health],
        "severity_distribution": [{"severity": s, "count": sev.get(s, 0)} for s in ("critical", "high", "medium", "low")],
        "alerts": sorted(alerts, key=lambda a: -SEV_ORDER.get(a["severity"], 0))[:12],
    }
