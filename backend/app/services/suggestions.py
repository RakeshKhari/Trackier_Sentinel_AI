"""Tenant-aware suggested questions and example IDs, derived deterministically from the tenant's own data."""
from __future__ import annotations

from collections import Counter

from sqlalchemy.orm import Session

from app.analytics.campaign_health import evaluate_all
from app.core.tenant_settings import get_thresholds
from app.repositories.tracking import TrackingRepository


def tenant_suggestions(db: Session, tenant_id: int) -> dict:
    repo = TrackingRepository(db, tenant_id)
    t = get_thresholds(db, tenant_id)
    questions: list[str] = []
    examples: list[dict] = []
    rejected = repo.postbacks(status="rejected")
    if rejected:
        camp = Counter(p.campaign_ref for p in rejected if p.campaign_ref).most_common(1)
        if camp:
            questions.append(f"Why are conversions missing for campaign {camp[0][0]}?")
        raw_clicks = repo.click_exists_many({v for p in rejected for v in [p.click_id] if v} |
                                            {kv.split("=", 1)[1] for p in rejected for kv in p.raw_query.split("&") if "=" in kv})
        for cid in sorted(raw_clicks)[:2]:
            examples.append({"click_id": cid, "label": "rejected postback"})
        if raw_clicks:
            questions.append(f"Investigate click ID {sorted(raw_clicks)[0]}")
    failed = Counter(p.publisher_id for p in repo.publisher_postbacks(status="failed")).most_common(1)
    if failed:
        questions.append(f"Why is publisher {repo.pub_ext(failed[0][0])} not receiving postbacks?")
        conv_ids = {p.conversion_id for p in repo.publisher_postbacks(publisher_id=failed[0][0], status="failed")}
        conv = next((c for c in repo.conversions() if c.id in conv_ids and c.click_id), None)
        if conv:
            examples.append({"click_id": conv.click_id, "label": "publisher postback failed"})
    health = evaluate_all(repo, t)
    worst = sorted((h for h in health if h.health_score is not None and h.anomalies), key=lambda h: h.health_score)
    if worst:
        questions.append(f"Check the health of campaign {worst[0].campaign_id}")
    questions += ["Show campaigns with declining conversion rates", "Find duplicate transaction IDs",
                  "Compare advertiser and platform conversions", "Find suspicious traffic spikes", "Find failed publisher postbacks"]
    if not examples:
        sample = repo.clicks()[:1]
        examples += [{"click_id": c.click_id, "label": "recent click"} for c in sample]
    return {"questions": list(dict.fromkeys(questions))[:8], "example_clicks": examples[:4]}
