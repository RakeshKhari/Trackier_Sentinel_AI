"""Read-only import of a Trackier network (e.g. demo.trackier.io) into Sentinel's schema.

Field mapping follows Trackier's official OpenAPI spec (github.com/trackier/api-docs). Rules:
* Never write to Trackier. Only TrackierClient (GET allow-list) is used.
* Never invent values. Data Trackier does not return (publisher assignments, campaign payout terms, inbound
  postback token status for successful postbacks) is left UNKNOWN and the engines report it as unknown.
* Imported records replace the tenant's previous import; investigations/history are kept.
* Truncation (row caps) is recorded in the data source and shown in the UI.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.data_source import DataSource, set_data_source
from app.core.masking import mask_query_string, mask_url
from app.core.security import hash_password
from app.integrations.trackier.client import TrackierClient
from app.models.entities import (
    Advertiser,
    AdvertiserPostback,
    Campaign,
    CampaignMetric,
    CampaignPublisher,
    Click,
    Conversion,
    PostbackProfile,
    Publisher,
    PublisherPostback,
    Tenant,
    User,
    utcnow,
)
from app.services.reporting import rebuild_campaign_metrics

log = logging.getLogger("sentinel.trackier.import")
ID_IN_LABEL = re.compile(r"\(ID:\s*(\d+)\)")
STATUS_MAP = {"approved": "approved", "pending": "pending", "extended": "pending", "rejected": "rejected", "cancelled": "rejected"}
UNKNOWN_ADV = "UNKNOWN"


def _dec(v) -> Decimal:
    try:
        return Decimal(str(v)) if v not in (None, "") else Decimal("0")
    except InvalidOperation:
        return Decimal("0")


def _dt(v) -> datetime | None:
    if not v:
        return None
    s = str(v).strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s[:19] if fmt != "%Y-%m-%d" else s[:10], fmt)
            return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d
        except ValueError:
            continue
    return None


def _ext(v) -> str | None:
    return None if v in (None, "") else str(v)


def ensure_tenant(db: Session, network: str, admin_email: str | None = None, admin_password: str | None = None) -> Tenant:
    slug = "trackier-" + re.sub(r"[^a-z0-9]+", "-", network.lower()).strip("-")
    tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
    if tenant is None:
        tenant = Tenant(slug=slug, name=f"{network} (Trackier, read-only import)", settings={})
        db.add(tenant)
        db.flush()
        # Profiles reflect Trackier's DOCUMENTED postback parameters (help.trackier.com 8107277 / 8107293).
        db.add(PostbackProfile(tenant_id=tenant.id, name="Trackier advertiser S2S postback (documented params)", integration_type="advertiser",
                               description="Inbound advertiser -> Trackier: https://<tracking-domain>/acquisition?click_id=...&security_token=... "
                                           "click_id carries the ADVERTISER's own macro for the stored Trackier click id, so its value is checked for presence only.",
                               macro_open="{", macro_close="}", require_https=True, is_example=False,
                               fields={"click_id": {"param": "click_id", "macro": "", "required": True, "kind": "macro"},
                                       "security_token": {"param": "security_token", "macro": "", "required": True, "kind": "secret"},
                                       "transaction_id": {"param": "txn_id", "macro": "", "required": False, "kind": "macro"},
                                       "amount": {"param": "sale_amount", "macro": "", "required": False, "kind": "macro"},
                                       "goal": {"param": "goal_value", "macro": "", "required": False, "kind": "macro"},
                                       "status": {"param": "status", "macro": "", "required": False, "kind": "macro"}}))
        db.add(PostbackProfile(tenant_id=tenant.id, name="Trackier publisher postback (documented macros)", integration_type="publisher",
                               description="Outbound Trackier -> publisher using Trackier macros, e.g. https://pub.example/postback?click_id={p1}&txn={txn_id}&payout={payout}.",
                               macro_open="{", macro_close="}", require_https=True, is_example=False,
                               fields={"click_id": {"param": "click_id", "macro": "p1", "required": True, "kind": "macro"},
                                       "transaction_id": {"param": "txn_id", "macro": "txn_id", "required": False, "kind": "macro"},
                                       "payout": {"param": "payout", "macro": "payout", "required": False, "kind": "macro"},
                                       "goal": {"param": "goal", "macro": "goal_value", "required": False, "kind": "macro"}}))
    if admin_email and admin_password and not db.scalar(select(User).where(User.email == admin_email)):
        db.add(User(tenant_id=tenant.id, email=admin_email, full_name=f"{network} admin", role="admin", password_hash=hash_password(admin_password)))
    db.commit()
    return tenant


def import_network(db: Session, client: TrackierClient, tenant_id: int, network: str, days: int | None = None,
                   end: datetime | None = None) -> dict:
    s = get_settings()
    days = days or s.trackier_sync_days
    end = (end or datetime.now(timezone.utc).replace(tzinfo=None)).replace(microsecond=0)
    start = end - timedelta(days=days)
    zone = s.trackier_timezone
    warnings: list[str] = []
    counts: Counter = Counter()

    # ---------------------------------------------------------------- reset this tenant's previous import
    for model in (PublisherPostback, Conversion, AdvertiserPostback, Click, CampaignMetric, CampaignPublisher, Campaign, Publisher, Advertiser):
        db.execute(delete(model).where(model.tenant_id == tenant_id))
    db.flush()

    # ---------------------------------------------------------------- reference data
    adv_by_ext: dict[str, Advertiser] = {}
    for a in client.iter_last_id("/v2/advertisers", "advertisers", limit=1000):
        ext = _ext(a.get("id"))
        if ext and ext not in adv_by_ext:
            adv_by_ext[ext] = Advertiser(tenant_id=tenant_id, external_id=ext, name=(a.get("company") or a.get("name") or f"Advertiser {ext}")[:200],
                                         txn_uniqueness_scope=None)
    adv_by_ext[UNKNOWN_ADV] = Advertiser(tenant_id=tenant_id, external_id=UNKNOWN_ADV, name="Unknown advertiser (unresolved campaign)")
    db.add_all(adv_by_ext.values())
    pub_by_ext: dict[str, Publisher] = {}
    for p in client.iter_last_id("/v2/publishers", "publishers", limit=1000):
        ext = _ext(p.get("id"))
        if ext and ext not in pub_by_ext:
            pub_by_ext[ext] = Publisher(tenant_id=tenant_id, external_id=ext, name=(p.get("company") or p.get("name") or f"Publisher {ext}")[:200])
    db.add_all(pub_by_ext.values())
    db.flush()
    camp_by_ext: dict[str, Campaign] = {}
    for c in client.iter_last_id("/v2/campaigns", "campaigns"):
        ext = _ext(c.get("id"))
        if not ext or ext in camp_by_ext:
            continue
        adv = adv_by_ext.get(_ext(c.get("advertiserId")) or "") or adv_by_ext[UNKNOWN_ADV]
        # Payout/revenue terms live in /v2/campaigns/{id}/payouts (not imported): defaults are 0 = unknown.
        camp_by_ext[ext] = Campaign(tenant_id=tenant_id, external_id=ext, name=(c.get("title") or f"Campaign {ext}")[:200], advertiser_id=adv.id,
                                    status=str(c.get("status") or "active")[:16], payout_model=str(c.get("commModel") or "unknown")[:16],
                                    default_revenue=Decimal("0"), default_payout=Decimal("0"), currency=str(c.get("currency") or "USD")[:3])
    db.add_all(camp_by_ext.values())
    db.flush()
    counts.update(advertisers=len(adv_by_ext) - 1, publishers=len(pub_by_ext), campaigns=len(camp_by_ext))

    def campaign_for(ext) -> Campaign | None:
        return camp_by_ext.get(_ext(ext) or "")

    def publisher_for(ext) -> Publisher | None:
        key = _ext(ext)
        if key and key not in pub_by_ext:
            pub_by_ext[key] = Publisher(tenant_id=tenant_id, external_id=key, name=f"Publisher {key}")
            db.add(pub_by_ext[key])
            db.flush()
        return pub_by_ext.get(key or "")

    # ---------------------------------------------------------------- clicks (report: pageToken pagination)
    fmt = "%Y-%m-%d %H:%M:%S"
    click_params = [("start", start.strftime(fmt)), ("end", end.strftime(fmt)), ("zone", zone)] + \
        [("fields[]", f) for f in ("campaign_id", "publisher_id", "ipaddr", "ua", "country", "created", "p1", "is_bot")]
    clicks, seen_clicks = [], set()
    for row in client.iter_page_token("/v2/reports/clicks", "clicks", click_params, limit=5000, max_rows=s.trackier_max_clicks):
        cid, camp, pub = _ext(row.get("id")), campaign_for(row.get("campaign_id")), publisher_for(row.get("publisher_id"))
        at = _dt(row.get("created"))
        if not cid or cid in seen_clicks or camp is None or pub is None or at is None:
            counts["clicks_skipped"] += 1
            continue
        seen_clicks.add(cid)
        ua = str(row.get("ua") or row.get("user_agent") or "")[:400]
        clicks.append(Click(tenant_id=tenant_id, click_id=cid, campaign_id=camp.id, publisher_id=pub.id, ip=str(row.get("ipaddr") or "")[:64],
                            country=str(row.get("country") or "--")[:2], user_agent=ua, device=str(row.get("device") or ("bot" if row.get("is_bot") else "unknown"))[:32],
                            sub1=_ext(row.get("p1")), clicked_at=at))
    if len(clicks) + counts["clicks_skipped"] >= s.trackier_max_clicks:
        warnings.append(f"Click import capped at {s.trackier_max_clicks:,} rows; click-level views cover a subset of the window.")
    db.add_all(clicks)
    db.flush()
    counts["clicks"] = len(clicks)

    # ---------------------------------------------------------------- conversions (page + limit)
    conv_params = [("start", start.strftime(fmt)), ("end", end.strftime(fmt)), ("zone", zone)]
    conv_by_ref: dict[str, Conversion] = {}
    for row in client.iter_pages("/v2/network/conversions", "conversions", conv_params, limit=1000, max_rows=s.trackier_max_conversions):
        ref, camp, pub = _ext(row.get("id")), campaign_for(row.get("campaign_id")), publisher_for(row.get("publisher_id"))
        created = _dt(row.get("created"))
        if not ref or camp is None or pub is None or created is None or ref in conv_by_ref:
            counts["conversions_skipped"] += 1
            continue
        adv = adv_by_ext.get(_ext(row.get("advertiser_id")) or "") or db.get(Advertiser, camp.advertiser_id)
        status = STATUS_MAP.get(str(row.get("status") or "").lower(), "pending")
        # Successful inbound postbacks are not exposed as logs; record the conversion's own evidence, clearly marked (CONV- prefix),
        # with amount=None so it can never create a false revenue mismatch, and token status unknown.
        apb = AdvertiserPostback(tenant_id=tenant_id, postback_ref=f"CONV-{ref}"[:40], advertiser_id=adv.id, campaign_ref=camp.external_id,
                                 click_id=_ext(row.get("click_id")), transaction_id=_ext(row.get("txn_id")), amount=None, currency=str(row.get("currency") or "USD")[:3],
                                 status_sent=str(row.get("status") or "")[:16] or None, raw_query="", token_status="unknown",
                                 conversion_time=created, received_at=created, processing_status="accepted", http_status=200,
                                 source_ip=_ext(row.get("ipaddr")))
        db.add(apb)
        db.flush()
        conv_by_ref[ref] = Conversion(tenant_id=tenant_id, conversion_ref=ref[:40], click_id=_ext(row.get("click_id")), campaign_id=camp.id, publisher_id=pub.id,
                                      advertiser_id=adv.id, advertiser_postback_id=apb.id, transaction_id=_ext(row.get("txn_id")), status=status,
                                      revenue=_dec(row.get("revenue")), payout=_dec(row.get("payout")), currency=str(row.get("currency") or "USD")[:3],
                                      goal=str(row.get("goal_name") or "default")[:32], conversion_time=created, created_at=created)
    if len(conv_by_ref) + counts["conversions_skipped"] >= s.trackier_max_conversions:
        warnings.append(f"Conversion import capped at {s.trackier_max_conversions:,} rows.")
    db.add_all(conv_by_ref.values())
    db.flush()
    counts["conversions"] = len(conv_by_ref)

    # ---------------------------------------------------------------- inbound postback failures (debug postback logs)
    log_params = [("start", start.strftime(fmt)), ("end", end.strftime(fmt))] + \
        [("fields[]", f) for f in ("clickId", "error", "campaign", "publisher", "url", "created", "requestIp")]
    n_logs = 0
    for row in _iter_logs(client, log_params):
        url = str(row.get("url") or "")
        query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True)) if url else {}
        click_id = _ext(row.get("click_id") or row.get("clickId") or query.get("click_id"))
        err = str(row.get("error") or "UNKNOWN").upper()
        if not click_id:
            code = "missing_click_id"
        elif err == "INVALID_CLICK_ID":
            code = "unknown_click_id" if click_id not in seen_clicks else "invalid_click_id"
        else:
            code = err.lower()[:48]
        cm = ID_IN_LABEL.search(str(row.get("campaign") or ""))
        camp = campaign_for(cm.group(1)) if cm else None
        adv = db.get(Advertiser, camp.advertiser_id) if camp else adv_by_ext[UNKNOWN_ADV]
        n_logs += 1
        db.add(AdvertiserPostback(tenant_id=tenant_id, postback_ref=f"TPL-{n_logs:07d}", advertiser_id=adv.id, campaign_ref=camp.external_id if camp else None,
                                  click_id=click_id, transaction_id=_ext(query.get("txn_id")), amount=_dec(query["sale_amount"]) if query.get("sale_amount") else None,
                                  status_sent=_ext(query.get("status")), raw_query=mask_query_string(urlsplit(url).query) if url else "",
                                  token_status="invalid" if "TOKEN" in err else "unknown", received_at=_dt(row.get("created")) or end,
                                  conversion_time=None, processing_status="rejected", error_code=code, http_status=400,
                                  source_ip=_ext(row.get("requestIp"))))
    counts["rejected_postbacks"] = n_logs

    # ---------------------------------------------------------------- outbound publisher postbacks (postback sent logs)
    sent_params = [("start", start.strftime("%Y-%m-%d")), ("end", end.strftime("%Y-%m-%d"))]
    n_sent = 0
    for row in client.iter_pages("/v2/reports/postback", "logs", sent_params, limit=1000, max_rows=50_000):
        conv = conv_by_ref.get(_ext(row.get("conversion_id")) or "")
        if conv is None:
            counts["publisher_postbacks_unmatched"] += 1
            continue
        try:
            http = int(str(row.get("status")).strip())
        except (TypeError, ValueError):
            http = None
        latency = re.match(r"(\d+)", str(row.get("latency") or ""))
        db.add(PublisherPostback(tenant_id=tenant_id, conversion_id=conv.id, publisher_id=conv.publisher_id,
                                 url_masked=mask_url(str(row.get("full_url") or ""))[:2000], status="success" if http and 200 <= http < 300 else "failed",
                                 http_status=http, attempts=int(row.get("attempts") or 1), error_message=None if http and 200 <= http < 300 else str(row.get("resp_body") or "")[:300] or None,
                                 response_ms=int(latency.group(1)) if latency else None, sent_at=_dt(row.get("created")) or conv.created_at))
        n_sent += 1
    counts["publisher_postbacks"] = n_sent
    db.commit()

    rebuild_campaign_metrics(db, tenant_id)
    ds = DataSource(type="trackier", network=network, last_sync_at=utcnow().isoformat(timespec="seconds"), last_sync_status="ok",
                    window_start=start.isoformat(), window_end=end.isoformat(), read_only=True)
    set_data_source(db, tenant_id, ds)
    tenant = db.get(Tenant, tenant_id)
    st = dict(tenant.settings or {})
    st["trackier_sync"] = {"counts": dict(counts), "warnings": warnings, "api_requests": client.requests_made,
                           "unknown_fields": ["publisher assignments", "campaign payout/revenue terms", "token status of accepted postbacks"]}
    tenant.settings = st
    db.commit()
    log.info("Trackier import %s: %s (warnings: %s)", network, dict(counts), warnings)
    return {"counts": dict(counts), "warnings": warnings, "window": [start.isoformat(), end.isoformat()], "api_requests": client.requests_made}


def _iter_logs(client: TrackierClient, params: list[tuple[str, str]]):
    """Debug postback logs: rows under `data` (spec x-examples) - tolerate `logs` too."""
    for page in range(1, 1000):
        data = client.get("/v2/network/postbacklogs", params + [("page", str(page)), ("limit", "1000")])
        rows = data.get("data") or data.get("logs") or []
        yield from rows
        if len(rows) < 1000:
            return
