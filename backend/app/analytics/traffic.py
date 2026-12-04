"""Traffic Anomaly Investigator - rule-based + statistical signals per publisher x campaign segment.

Classification is graded on the NUMBER of independent signals; a single signal never yields
"High-risk pattern", and no output labels a publisher fraudulent.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
from pydantic import BaseModel

from app.core.tenant_settings import TenantThresholds
from app.repositories.tracking import TrackingRepository

BOT_UA_TOKENS = ("headless", "phantomjs", "python-requests", "curl/", "bot", "spider", "crawler", "selenium")
CLASSES = ["Normal", "Unusual", "Requires investigation", "High-risk pattern"]
INSUFFICIENT = "Insufficient data"


class TrafficSignal(BaseModel):
    code: str
    title: str
    detail: str
    value: float | None = None
    threshold: float | None = None
    evidence: dict = {}


class TrafficSegment(BaseModel):
    publisher_id: str
    publisher_name: str
    campaign_id: str
    campaign_name: str
    clicks: int
    conversions: int
    cvr_pct: float | None
    classification: str
    signals: list[TrafficSignal]
    explanation: str


class TrafficReport(BaseModel):
    filters: dict
    totals: dict
    segments: list[TrafficSegment]
    daily_clicks: list[dict]
    hourly_clicks_peak_day: list[dict]
    countries: list[dict]
    user_agents: list[dict]
    ip_subnets: list[dict]
    classification_counts: dict


def _ua_family(ua: str) -> str:
    low = ua.lower()
    if "headless" in low:
        return "HeadlessChrome"
    for name in ("firefox", "edg", "chrome", "safari"):
        if name in low:
            return {"edg": "Edge"}.get(name, name.title())
    return "Other"


def analyze_traffic(repo: TrackingRepository, t: TenantThresholds, campaign_ext: str | None = None, publisher_ext: str | None = None,
                    start: datetime | None = None, end: datetime | None = None) -> TrafficReport:
    camp = repo.campaign_by_ext(campaign_ext) if campaign_ext else None
    pub = repo.publisher_by_ext(publisher_ext) if publisher_ext else None
    if campaign_ext and not camp:
        raise LookupError(f"Campaign {campaign_ext} not found")
    if publisher_ext and not pub:
        raise LookupError(f"Publisher {publisher_ext} not found")
    clicks = repo.clicks(campaign_id=camp.id if camp else None, publisher_id=pub.id if pub else None)
    df = pd.DataFrame([{"click_id": c.click_id, "campaign_id": c.campaign_id, "publisher_id": c.publisher_id, "ip": c.ip,
                        "country": c.country, "ua": c.user_agent, "at": c.clicked_at} for c in clicks])
    if not df.empty:
        if start:
            df = df[df["at"] >= start]
        if end:
            df = df[df["at"] <= end]
    filters = {"campaign_id": campaign_ext, "publisher_id": publisher_ext, "start": start.isoformat() if start else None, "end": end.isoformat() if end else None}
    if df.empty:
        return TrafficReport(filters=filters, totals={"clicks": 0, "conversions": 0}, segments=[], daily_clicks=[], hourly_clicks_peak_day=[],
                             countries=[], user_agents=[], ip_subnets=[], classification_counts={c: 0 for c in [*CLASSES, INSUFFICIENT]})

    df["day"] = df["at"].dt.date
    df["subnet"] = df["ip"].str.rsplit(".", n=1).str[0] + ".0/24"
    df["ua_family"] = df["ua"].map(_ua_family)
    convs = [c for c in repo.conversions(campaign_id=camp.id if camp else None, publisher_id=pub.id if pub else None)]
    click_time = dict(zip(df["click_id"], df["at"]))
    cdf = pd.DataFrame([{"click_id": c.click_id, "campaign_id": c.campaign_id, "publisher_id": c.publisher_id,
                         "ctit": (c.conversion_time - click_time[c.click_id]).total_seconds()} for c in convs if c.click_id in click_time])

    # Campaign-level geo baseline (all publishers) for "unexpected geo" detection
    all_campaign_clicks = {cid: None for cid in df["campaign_id"].unique()}
    geo_base: dict[int, pd.Series] = {}
    for cid in all_campaign_clicks:
        full = pd.DataFrame([{"publisher_id": c.publisher_id, "country": c.country} for c in repo.clicks(campaign_id=int(cid))])
        geo_base[int(cid)] = full

    segments: list[TrafficSegment] = []
    for (cid, pid), seg in df.groupby(["campaign_id", "publisher_id"]):
        cid, pid = int(cid), int(pid)
        n = len(seg)
        seg_conv = cdf[(cdf["campaign_id"] == cid) & (cdf["publisher_id"] == pid)] if not cdf.empty else cdf
        nconv = len(seg_conv)
        signals: list[TrafficSignal] = []
        if n >= t.min_clicks_for_traffic_analysis:
            # 1. click spike (robust z-score with median/MAD of daily clicks)
            daily = seg.groupby("day").size()
            if len(daily) >= 5:
                med = float(daily.median())
                mad = float((daily - med).abs().median()) or 1.0
                peak_day, peak = daily.idxmax(), int(daily.max())
                z = 0.6745 * (peak - med) / mad
                if z >= t.spike_zscore and peak >= 3 * max(med, 1):
                    day_seg = seg[seg["day"] == peak_day]
                    hours = day_seg["at"].dt.hour.value_counts()
                    signals.append(TrafficSignal(code="CLICK_SPIKE", title="Sudden click spike",
                                                 detail=f"{peak} clicks on {peak_day} vs median {med:.0f}/day (robust z={z:.1f}); {int(hours.max())} clicks in hour {int(hours.idxmax()):02d}:00 UTC.",
                                                 value=round(z, 2), threshold=t.spike_zscore, evidence={"day": str(peak_day), "clicks": peak, "median": med}))
            # 2. IP concentration
            subnets = seg["subnet"].value_counts()
            top_share = subnets.iloc[0] / n * 100
            repeated = seg["ip"].value_counts()
            heavy = repeated[repeated >= 5]
            if top_share >= t.ip_concentration_pct:
                signals.append(TrafficSignal(code="IP_CONCENTRATION", title="Repeated IP pattern",
                                             detail=f"{top_share:.1f}% of clicks come from subnet {subnets.index[0]}; {len(heavy)} IPs generated >=5 clicks each.",
                                             value=round(top_share, 1), threshold=t.ip_concentration_pct,
                                             evidence={"subnet": subnets.index[0], "subnet_clicks": int(subnets.iloc[0]), "heavy_ips": int(len(heavy))}))
            # 3. Geo concentration in a country uncommon for the campaign
            geo = seg["country"].value_counts(normalize=True) * 100
            top_cc, top_cc_share = geo.index[0], float(geo.iloc[0])
            others = geo_base[cid][geo_base[cid]["publisher_id"] != pid]
            other_share = float((others["country"] == top_cc).mean() * 100) if len(others) else 0.0
            if top_cc_share >= t.geo_concentration_pct * 0.5 and other_share < 2.0:
                signals.append(TrafficSignal(code="GEO_CONCENTRATION", title="Suspicious geographic concentration",
                                             detail=f"{top_cc_share:.1f}% of clicks from {top_cc}, a country that accounts for {other_share:.1f}% of this campaign's other traffic.",
                                             value=round(top_cc_share, 1), threshold=t.geo_concentration_pct * 0.5, evidence={"country": top_cc, "campaign_share_elsewhere_pct": round(other_share, 2)}))
            # 4. User-agent distribution
            ua = seg["ua"].value_counts(normalize=True) * 100
            bot_share = float(seg["ua"].str.lower().apply(lambda u: any(tok in u for tok in BOT_UA_TOKENS)).mean() * 100)
            if float(ua.iloc[0]) >= t.ua_concentration_pct or bot_share >= 10:
                signals.append(TrafficSignal(code="UA_ANOMALY", title="Abnormal user-agent distribution",
                                             detail=f"Top user agent covers {float(ua.iloc[0]):.1f}% of clicks; {bot_share:.1f}% carry automation markers (e.g. headless browser).",
                                             value=round(max(float(ua.iloc[0]), bot_share), 1), threshold=t.ua_concentration_pct,
                                             evidence={"top_ua_family": _ua_family(ua.index[0]), "automation_share_pct": round(bot_share, 1)}))
        # 5. Click-to-conversion timing (works on small samples too)
        if nconv >= 3:
            fast = seg_conv[seg_conv["ctit"] < t.min_click_to_conversion_seconds]
            share = len(fast) / nconv * 100
            if share >= 30:
                signals.append(TrafficSignal(code="FAST_CTIT", title="Unusual click-to-conversion timing",
                                             detail=f"{len(fast)} of {nconv} conversions ({share:.0f}%) happened < {t.min_click_to_conversion_seconds}s after the click (median {seg_conv['ctit'].median():.0f}s).",
                                             value=round(share, 1), threshold=30, evidence={"fast_conversions": int(len(fast)), "median_ctit_s": float(seg_conv['ctit'].median())}))
        cls = CLASSES[min(len(signals), 3)]
        if not signals and n < t.min_clicks_for_traffic_analysis and nconv < 3:
            # Too few clicks to evaluate: never claim the traffic is "Normal"
            cls = INSUFFICIENT
            expl = f"Only {n} clicks (minimum {t.min_clicks_for_traffic_analysis}) - not enough data to assess traffic quality."
        elif signals:
            expl = (f"{len(signals)} independent signal(s): " + "; ".join(s.title.lower() for s in signals) +
                    ". " + ("Multiple corroborating signals - prioritise review with the publisher." if len(signals) >= 3 else
                            "Not sufficient on its own to conclude invalid traffic; gather more evidence."))
        else:
            expl = "No traffic-quality signals exceeded configured thresholds."
        p, c = repo.publishers[pid], repo.campaigns[cid]
        segments.append(TrafficSegment(publisher_id=p.external_id, publisher_name=p.name, campaign_id=c.external_id, campaign_name=c.name,
                                       clicks=n, conversions=nconv, cvr_pct=round(nconv / n * 100, 2) if n else None,
                                       classification=cls, signals=signals, explanation=expl))
    segments.sort(key=lambda s: (-(CLASSES.index(s.classification) if s.classification in CLASSES else -1), -s.clicks))

    daily = df.groupby("day").size()
    peak_day = daily.idxmax()
    hourly = df[df["day"] == peak_day]["at"].dt.hour.value_counts().reindex(range(24), fill_value=0)
    # clicks belonging to flagged publisher x campaign SEGMENTS (not every click of a flagged publisher)
    flagged_segments = {(s.publisher_id, s.campaign_id) for s in segments if s.classification in CLASSES[1:]}
    seg_key = df["publisher_id"].map(lambda x: repo.publishers[int(x)].external_id) + "|" + df["campaign_id"].map(lambda x: repo.campaigns[int(x)].external_id)
    df = df.assign(flagged=seg_key.isin({f"{p}|{c}" for p, c in flagged_segments}))
    daily_rows = [{"day": d.isoformat(), "clicks": int(len(g)), "flagged_clicks": int(g["flagged"].sum())} for d, g in df.groupby("day")]
    countries = df["country"].value_counts().head(12)
    uas = df["ua_family"].value_counts()
    subnets = df["subnet"].value_counts().head(10)
    return TrafficReport(
        filters=filters,
        totals={"clicks": int(len(df)), "conversions": int(len(cdf)), "segments": len(segments),
                "unique_ips": int(df["ip"].nunique()), "countries": int(df["country"].nunique())},
        segments=segments, daily_clicks=daily_rows,
        hourly_clicks_peak_day=[{"hour": f"{h:02d}:00", "clicks": int(v), "day": str(peak_day)} for h, v in hourly.items()],
        countries=[{"country": k, "clicks": int(v), "share_pct": round(v / len(df) * 100, 2)} for k, v in countries.items()],
        user_agents=[{"family": k, "clicks": int(v), "share_pct": round(v / len(df) * 100, 2)} for k, v in uas.items()],
        ip_subnets=[{"subnet": k, "clicks": int(v), "share_pct": round(v / len(df) * 100, 2)} for k, v in subnets.items()],
        classification_counts={c: sum(1 for s in segments if s.classification == c) for c in [*CLASSES, INSUFFICIENT]},
    )
