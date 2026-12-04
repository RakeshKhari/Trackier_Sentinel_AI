"""Business impact of detected tracking issues - computed deterministically from the tenant's records.

Every figure is derived from stored events (no assumed rates, no ROI claims). Values that rely on a model
(the conversion shortfall) are explicitly flagged as estimates with their method.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from urllib.parse import parse_qsl

from app.analytics.campaign_health import CampaignHealth
from app.analytics.traffic import TrafficReport
from app.core.tenant_settings import TenantThresholds
from app.repositories.tracking import TrackingRepository

D0 = Decimal("0")


def _money(v: Decimal) -> str:
    return f"{v.quantize(Decimal('0.01'))}"


def business_impact(repo: TrackingRepository, t: TenantThresholds, health: list[CampaignHealth], traffic: TrafficReport,
                    duplicate_rows: list[dict]) -> dict:
    items: list[dict] = []

    # 1) Conversions the advertiser reported but the platform could not attribute (rejected postbacks)
    rejected = repo.postbacks(status="rejected")
    reported_amount = sum((Decimal(p.amount) for p in rejected if p.amount is not None), D0)
    candidate_clicks = {p.click_id for p in rejected if p.click_id} | {v for p in rejected for _, v in parse_qsl(p.raw_query)}
    known = repo.click_exists_many(candidate_clicks)
    clicks_by_id = {c.click_id: c for c in repo.clicks() if c.click_id in known}
    payout_uncredited = D0
    resolvable = 0
    by_campaign: dict[str, int] = defaultdict(int)
    for p in rejected:
        cid = p.click_id if p.click_id in clicks_by_id else next((v for _, v in parse_qsl(p.raw_query) if v in clicks_by_id), None)
        if p.campaign_ref:
            by_campaign[p.campaign_ref] += 1
        if cid:
            resolvable += 1
            payout_uncredited += Decimal(repo.campaigns[clicks_by_id[cid].campaign_id].default_payout)
    items.append({
        "key": "unattributed_conversions", "label": "Unattributed advertiser-reported conversions", "kind": "measured",
        "value": len(rejected), "unit": "conversions",
        "money": _money(reported_amount), "money_label": "advertiser-reported amount",
        "detail": f"{len(rejected)} advertiser postbacks were rejected, so these conversions are missing from platform reporting; "
                  f"{resolvable} can be traced to a recorded click and are recoverable once the integration is fixed.",
        "breakdown": dict(sorted(by_campaign.items(), key=lambda kv: -kv[1])),
        "link": "/attribution",
    })
    items.append({
        "key": "payout_uncredited", "label": "Publisher payout not credited", "kind": "measured",
        "value": resolvable, "unit": "conversions",
        # payout terms may be unknown for imported networks: never show a misleading $0
        "money": _money(payout_uncredited) if payout_uncredited > 0 else None, "money_label": "campaign default payout" if payout_uncredited > 0 else None,
        "detail": "Publishers drove these traceable conversions but were not credited because attribution failed upstream.",
        "link": "/attribution",
    })

    # 2) Publisher notifications that never arrived
    failed = repo.publisher_postbacks(status="failed")
    conv_by_id = {c.id: c for c in repo.conversions()}
    failed_payout = sum((Decimal(conv_by_id[p.conversion_id].payout) for p in failed if p.conversion_id in conv_by_id), D0)
    pubs = sorted({repo.pub_ext(p.publisher_id) for p in failed})
    items.append({
        "key": "publisher_notifications_failed", "label": "Publisher notifications not delivered", "kind": "measured",
        "value": len(failed), "unit": "postbacks", "money": _money(failed_payout), "money_label": "payout on affected conversions",
        "detail": f"Conversions were attributed but publishers ({', '.join(pubs) or 'none'}) were not notified - their own reporting under-counts.",
        "link": "/command-center",
    })

    # 3) Duplicate exposure and amount mismatches
    dup_rev = sum((Decimal(r["revenue_at_risk"]) for r in duplicate_rows), D0)
    dup_pay = sum((Decimal(r["payout_at_risk"]) for r in duplicate_rows), D0)
    items.append({
        "key": "duplicate_exposure", "label": "Duplicate-transaction exposure", "kind": "measured",
        "value": len(duplicate_rows), "unit": "transactions", "money": _money(dup_rev), "money_label": f"extra revenue booked (payout {_money(dup_pay)})",
        "detail": "Revenue and payout booked more than once for the same transaction within its uniqueness scope.",
        "link": "/reconciliation",
    })
    tol = Decimal(str(t.revenue_tolerance))
    pbs = {p.id: p for p in repo.postbacks(status="accepted")}
    mismatch = [(pbs[c.advertiser_postback_id], c) for c in conv_by_id.values()
                if c.advertiser_postback_id in pbs and pbs[c.advertiser_postback_id].amount is not None
                and abs(Decimal(pbs[c.advertiser_postback_id].amount) - Decimal(c.revenue)) > tol]
    gap = sum((abs(Decimal(p.amount) - Decimal(c.revenue)) for p, c in mismatch), D0)
    items.append({
        "key": "revenue_mismatch", "label": "Revenue booked differently from advertiser amount", "kind": "measured",
        "value": len(mismatch), "unit": "conversions", "money": _money(gap), "money_label": "absolute difference",
        "detail": "Booked revenue differs from the amount in the advertiser's postback; needs finance review before invoicing.",
        "link": "/reconciliation",
    })

    # 4) Estimated conversion shortfall for campaigns with a significant CVR decline (labelled as an estimate)
    shortfall = 0.0
    parts, excluded = [], []
    for h in health:
        codes = {a.code for a in h.anomalies}
        if "CVR_DECLINE" in codes and "CLICKS_SPIKE" in codes:
            excluded.append(h.campaign_id)  # CVR fell because suspicious clicks inflated the denominator - not lost conversions
            continue
        if "CVR_DECLINE" in codes and h.baseline.get("cvr_pct"):
            expected = h.recent["clicks"] * h.baseline["cvr_pct"] / 100
            missing = max(0.0, expected - h.recent["conversions"])
            shortfall += missing
            parts.append(f"{h.campaign_id} {missing:.0f}")
    items.append({
        "key": "conversion_shortfall", "label": "Estimated conversion shortfall", "kind": "estimate",
        "value": round(shortfall), "unit": "conversions", "money": None, "money_label": None,
        "detail": ("Estimate: recent clicks x each campaign's own baseline CVR, minus recorded conversions, for campaigns with a "
                   f"statistically significant CVR decline ({', '.join(parts) or 'none'}). It is not a measured loss."
                   + (f" Excluded {', '.join(excluded)}: its CVR fell because a click spike inflated the denominator, not because conversions were lost." if excluded else "")),
        "link": "/campaigns",
    })

    # 5) Traffic needing review
    flagged = [s for s in traffic.segments if s.classification in ("High-risk pattern", "Requires investigation")]
    items.append({
        "key": "traffic_under_review", "label": "Clicks in high-risk traffic segments", "kind": "measured",
        "value": sum(s.clicks for s in flagged), "unit": "clicks", "money": None, "money_label": None,
        "detail": f"{len(flagged)} publisher x campaign segment(s) with multiple corroborating traffic-quality signals - review before paying out.",
        "link": "/traffic",
    })
    return {"currency": "USD", "data_origin": "synthetic", "items": items,
            "note": "Computed from the tenant's tracking records. Measured values are sums of stored amounts; estimates are labelled with their method."}
