"""Campaign Health Monitor - deterministic metrics, baselines and anomaly detection.

Each campaign is compared to ITS OWN historical baseline (no global expected CVR is assumed).
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel

from app.core.tenant_settings import TenantThresholds
from app.models.entities import Campaign, CampaignMetric
from app.repositories.tracking import TrackingRepository

PENALTY = {"critical": 40, "high": 25, "medium": 12, "low": 5, "info": 0}


class CampaignAnomaly(BaseModel):
    code: str
    metric: str
    severity: str
    title: str
    description: str
    baseline: float | None
    observed: float | None
    change_pct: float | None
    first_observed: date | None = None
    explanations: list[str] = []
    next_steps: list[str] = []


class CampaignHealth(BaseModel):
    campaign_id: str
    name: str
    advertiser_id: str
    advertiser_name: str
    payout_model: str
    status: str  # healthy | warning | critical | insufficient_data
    health_score: int | None  # None when there is too little data to score
    totals: dict
    recent: dict
    baseline: dict
    anomalies: list[CampaignAnomaly]
    daily: list[dict]
    window: dict


def _rate(n: float, d: float) -> float | None:
    return round(n / d * 100, 2) if d else None


def _agg(rows: list[CampaignMetric]) -> dict:
    clicks = sum(r.clicks for r in rows)
    conv = sum(r.conversions for r in rows)
    approved = sum(r.approved for r in rows)
    rejected = sum(r.rejected for r in rows)
    pending = sum(r.pending for r in rows)
    revenue = sum((Decimal(r.revenue) for r in rows), Decimal("0"))
    payout = sum((Decimal(r.payout) for r in rows), Decimal("0"))
    apb = sum(r.adv_postbacks for r in rows)
    apbf = sum(r.adv_postbacks_failed for r in rows)
    ppb = sum(r.pub_postbacks for r in rows)
    ppbf = sum(r.pub_postbacks_failed for r in rows)
    return {
        "clicks": clicks, "conversions": conv, "approved": approved, "rejected": rejected, "pending": pending,
        "cvr_pct": _rate(conv, clicks), "rejected_pct": _rate(rejected, conv),
        "revenue": f"{revenue:.2f}", "payout": f"{payout:.2f}", "margin": f"{revenue - payout:.2f}",
        # EPC only when there is enough click volume to be meaningful
        "epc": f"{(revenue / clicks):.4f}" if clicks >= 100 else None,
        "advertiser_postbacks": apb, "advertiser_postback_success_pct": _rate(apb - apbf, apb),
        "publisher_postbacks": ppb, "publisher_postback_success_pct": _rate(ppb - ppbf, ppb),
        "days": len({r.day for r in rows}),
    }


def _per_day(total: float, days: int) -> float:
    return total / days if days else 0.0


def _poisson_z(observed: float, expected: float) -> float:
    """z-score of an observed count against a Poisson expectation."""
    return (observed - expected) / math.sqrt(expected) if expected > 0 else 0.0


def _binomial_z(successes: int, trials: int, p0: float) -> float:
    var = trials * p0 * (1 - p0)
    return (successes - trials * p0) / math.sqrt(var) if var > 0 else 0.0


Z_SIGNIFICANT = 2.5


def evaluate_campaign(camp: Campaign, rows: list[CampaignMetric], repo: TrackingRepository, t: TenantThresholds,
                      end: date | None = None) -> CampaignHealth:
    by_day: dict[date, CampaignMetric] = {r.day: r for r in rows}
    end = end or (max(by_day) if by_day else date.today())
    recent_start = end - timedelta(days=t.recent_window_days - 1)
    base_start = recent_start - timedelta(days=t.baseline_window_days)
    recent_rows = [r for r in rows if recent_start <= r.day <= end]
    base_rows = [r for r in rows if base_start <= r.day < recent_start]
    totals, recent, base = _agg(rows), _agg(recent_rows), _agg(base_rows)
    anomalies: list[CampaignAnomaly] = []
    rd, bd = t.recent_window_days, t.baseline_window_days

    def change(o: float, b: float) -> float | None:
        return round((o - b) / b * 100, 1) if b else None

    # Volume changes (daily averages)
    for metric, label in (("clicks", "Click volume"), ("conversions", "Conversion volume")):
        b, o = _per_day(base[metric], bd), _per_day(recent[metric], rd)
        ch = change(o, b)
        z = _poisson_z(recent[metric], b * rd)
        if ch is not None and abs(ch) >= t.volume_change_threshold_pct and b >= 1 and abs(z) >= Z_SIGNIFICANT:
            sev = "high" if abs(ch) >= 2 * t.volume_change_threshold_pct or (metric == "conversions" and ch < 0) else "medium"
            anomalies.append(CampaignAnomaly(code=f"{metric.upper()}_{'SPIKE' if ch > 0 else 'DROP'}", metric=metric, severity=sev,
                                             title=f"{label} {'increased' if ch > 0 else 'decreased'} {abs(ch):.0f}%",
                                             description=f"{label}: {o:.1f}/day in the last {rd} days vs {b:.1f}/day baseline ({ch:+.1f}%, z={z:+.1f}).",
                                             baseline=round(b, 2), observed=round(o, 2), change_pct=ch))

    # Conversion rate decline (relative), only with a meaningful baseline sample
    bc, rc = base["cvr_pct"], recent["cvr_pct"]
    if bc and rc is not None and base["conversions"] >= t.min_baseline_conversions:
        drop = (bc - rc) / bc * 100
        bz = _binomial_z(recent["conversions"], recent["clicks"], bc / 100)
        if drop >= t.cvr_drop_threshold_pct and bz <= -Z_SIGNIFICANT:
            daily_base = [by_day[d].conversions / by_day[d].clicks for d in by_day if base_start <= d < recent_start and by_day[d].clicks]
            mu = statistics.mean(daily_base) if daily_base else 0
            sd = statistics.pstdev(daily_base) if len(daily_base) > 1 else 0
            z = round((rc / 100 - mu) / sd, 2) if sd else None
            first = next((d for d in sorted(by_day) if recent_start <= d <= end and by_day[d].clicks and
                          (by_day[d].conversions / by_day[d].clicks * 100) < bc * (1 - t.cvr_drop_threshold_pct / 100)), None)
            clicks_ch = change(_per_day(recent["clicks"], rd), _per_day(base["clicks"], bd)) or 0
            stable = abs(clicks_ch) < t.volume_change_threshold_pct / 2
            rej_recent = sum(r.adv_postbacks_failed for r in recent_rows)
            expl = []
            if stable:
                expl.append(f"Click volume is stable ({clicks_ch:+.1f}%), so the decline is not explained by lower traffic.")
            if rej_recent:
                expl.append(f"{rej_recent} advertiser postbacks were rejected in the same window - platform-side tracking failures likely contribute.")
            else:
                expl.append("No advertiser postbacks were rejected in the window - the platform is not discarding conversions it received.")
            anomalies.append(CampaignAnomaly(
                code="CVR_DECLINE", metric="cvr_pct", severity="critical" if drop >= 70 else "high",
                title=f"Conversion rate down {drop:.0f}%",
                description=f"CVR {rc:.2f}% over the last {rd} days vs {bc:.2f}% baseline ({-drop:+.1f}%)" + f", binomial z={bz:.1f}" + (f", daily z={z}" if z is not None else "") + (f"; first affected day {first}." if first else "."),
                baseline=bc, observed=rc, change_pct=round(-drop, 1), first_observed=first, explanations=expl,
                next_steps=["Investigate missing conversions for this campaign in Attribution Detective.",
                            "Run Conversion Reconciliation against the advertiser's report for the decline window.",
                            "Ask the advertiser about funnel, landing page or postback changes on the first affected day."]))

    # Revenue / payout change
    for metric in ("revenue", "payout"):
        b, o = _per_day(float(base[metric]), bd), _per_day(float(recent[metric]), rd)
        ch = change(o, b)
        conv_z = _poisson_z(recent["conversions"], _per_day(base["conversions"], bd) * rd)
        if ch is not None and abs(ch) >= t.volume_change_threshold_pct and b > 0 and abs(conv_z) >= Z_SIGNIFICANT:
            anomalies.append(CampaignAnomaly(code=f"{metric.upper()}_CHANGE", metric=metric, severity="medium",
                                             title=f"{metric.title()} {'up' if ch > 0 else 'down'} {abs(ch):.0f}%",
                                             description=f"Daily {metric} {o:.2f} vs {b:.2f} baseline ({ch:+.1f}%).",
                                             baseline=round(b, 2), observed=round(o, 2), change_pct=ch))

    # Rejected conversion share
    base_rej = (base["rejected"] / base["conversions"]) if base["conversions"] else 0.06
    rej_z = _binomial_z(recent["rejected"], recent["conversions"], max(base_rej, 0.01))
    if (recent["rejected_pct"] is not None and recent["conversions"] >= 5
            and recent["rejected_pct"] >= t.rejected_rate_threshold_pct and rej_z >= Z_SIGNIFICANT):
        anomalies.append(CampaignAnomaly(code="REJECTED_RATE", metric="rejected_pct", severity="medium",
                                         title=f"Rejected conversions at {recent['rejected_pct']:.1f}%",
                                         description=f"{recent['rejected']} of {recent['conversions']} recent conversions were rejected (threshold {t.rejected_rate_threshold_pct:g}%).",
                                         baseline=base["rejected_pct"], observed=recent["rejected_pct"], change_pct=None))

    # Postback failure rates
    for key, metric, label in (("advertiser_postback_success_pct", "adv_postback_failure_pct", "Advertiser postback"),
                               ("publisher_postback_success_pct", "pub_postback_failure_pct", "Publisher postback")):
        s = recent[key]
        col = "adv_postbacks_failed" if key.startswith("advertiser") else "pub_postbacks_failed"
        failed_n = sum(getattr(r, col) for r in recent_rows)
        if s is not None and (100 - s) >= t.postback_failure_threshold_pct and failed_n >= 3:
            fail = round(100 - s, 2)
            bs = base[key]
            first = next((r.day for r in sorted(recent_rows, key=lambda r: r.day) if getattr(r, col) > 0), None)
            anomalies.append(CampaignAnomaly(code=metric.upper(), metric=metric, severity="high" if fail >= 20 else "medium",
                                             title=f"{label} failure rate {fail:.1f}%",
                                             description=f"{label} failures at {fail:.1f}% in the last {rd} days (baseline {100 - bs if bs is not None else 0:.1f}%, threshold {t.postback_failure_threshold_pct:g}%)" + (f"; first failure {first}." if first else "."),
                                             baseline=round(100 - bs, 2) if bs is not None else None, observed=fail, change_pct=None, first_observed=first,
                                             next_steps=["Open Attribution Detective -> missing conversions for this campaign." if key.startswith("advertiser")
                                                         else "Investigate publisher postbacks for the affected publishers."]))

    score = max(0, 100 - sum(PENALTY[a.severity] for a in anomalies))
    if totals["clicks"] < 50:
        status = "insufficient_data"
        score = None  # a score would be misleading without a baseline
    else:
        status = "healthy" if score >= 80 else "warning" if score >= 55 else "critical"
    daily = [{"day": d.isoformat(), "clicks": m.clicks, "conversions": m.conversions, "approved": m.approved, "rejected": m.rejected,
              "pending": m.pending, "cvr_pct": _rate(m.conversions, m.clicks), "revenue": float(m.revenue), "payout": float(m.payout),
              "adv_postbacks_failed": m.adv_postbacks_failed, "pub_postbacks_failed": m.pub_postbacks_failed}
             for d, m in sorted(by_day.items())]
    adv = repo.advertisers.get(camp.advertiser_id)
    return CampaignHealth(
        campaign_id=camp.external_id, name=camp.name, advertiser_id=adv.external_id if adv else "?", advertiser_name=adv.name if adv else "?",
        payout_model=camp.payout_model, status=status, health_score=score, totals=totals, recent=recent, baseline=base,
        anomalies=sorted(anomalies, key=lambda a: -PENALTY[a.severity]), daily=daily,
        window={"recent_start": recent_start.isoformat(), "end": end.isoformat(), "baseline_start": base_start.isoformat(),
                "recent_days": rd, "baseline_days": bd},
    )


def evaluate_all(repo: TrackingRepository, t: TenantThresholds) -> list[CampaignHealth]:
    rows_by_camp: dict[int, list[CampaignMetric]] = defaultdict(list)
    all_rows = repo.metrics()
    for r in all_rows:
        rows_by_camp[r.campaign_id].append(r)
    end = max((r.day for r in all_rows), default=None)
    return [evaluate_campaign(c, rows_by_camp.get(c.id, []), repo, t, end) for c in repo.campaigns.values()]
