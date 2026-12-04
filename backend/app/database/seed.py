"""Deterministic synthetic data seeder.

ALL DATA PRODUCED HERE IS SYNTHETIC. It models generic affiliate-tracking workflows and does not
reflect any real Trackier customer, API contract or internal schema.

Ten demonstration scenarios are injected with fixed IDs/timestamps (see docs/demo_scenarios.md).
"""
from __future__ import annotations

import csv
import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT
from app.core.masking import csv_safe
from app.core.security import hash_password
from app.database.session import Base, get_engine
from app.models.entities import (
    Advertiser,
    AdvertiserPostback,
    Campaign,
    CampaignPublisher,
    Click,
    Conversion,
    PostbackProfile,
    Publisher,
    PublisherPostback,
    Tenant,
    User,
)
from app.services.reporting import rebuild_campaign_metrics

log = logging.getLogger("sentinel.seed")

SEED = 2  # chosen so that only the injected scenarios trigger anomalies
DATA_START = datetime(2026, 11, 1)
DATA_END = datetime(2026, 11, 30, 23, 59, 59)  # fixed anchor => reproducible scenarios
DAYS = 30

DEMO_USERS = [
    # (tenant_slug, email, name, role, password)  -- LOCAL DEVELOPMENT CREDENTIALS ONLY
    ("demo-network", "admin@demo.sentinel", "Asha Admin", "admin", "Admin@123"),
    ("demo-network", "analyst@demo.sentinel", "Ravi Analyst", "analyst", "Analyst@123"),
    ("demo-network", "viewer@demo.sentinel", "Vera Viewer", "viewer", "Viewer@123"),
    ("northwind", "admin@northwind.sentinel", "Nora Northwind", "admin", "Northwind@123"),
]

ADVERTISERS = [
    ("ADV001", "FinSave Bank"),
    ("ADV002", "ShopNest Retail"),
    ("ADV003", "PlayArena Games"),
    ("ADV004", "TravelGo"),
    ("ADV005", "StreamMax Media"),
]

PUBLISHERS = [
    ("PUB001", "CashbackHub"),
    ("PUB002", "DealsDaily"),
    ("PUB003", "CouponCraze"),
    ("PUB004", "TravelTips Blog"),
    ("PUB005", "AppReach Network"),
    ("PUB006", "GameZone Media"),
    ("PUB007", "BlueOcean Traffic"),
    ("PUB008", "SocialBuzz Ads"),
    ("PUB009", "RewardRush"),
    ("PUB010", "NativeFeed"),
]


@dataclass
class CampaignSpec:
    ext: str
    name: str
    adv: str
    revenue: Decimal
    payout: Decimal
    clicks_per_day: int
    cvr: float
    publishers: list[str]
    geos: list[tuple[str, float]]


CAMPAIGNS = [
    CampaignSpec("CMP001", "FinSave Credit Card - US", "ADV001", Decimal("40.00"), Decimal("30.00"), 45, 0.07, ["PUB001", "PUB002", "PUB010"], [("US", 0.9), ("CA", 0.1)]),
    CampaignSpec("CMP002", "FinSave Personal Loan - IN", "ADV001", Decimal("12.00"), Decimal("8.50"), 50, 0.06, ["PUB003", "PUB005", "PUB008"], [("IN", 0.95), ("AE", 0.05)]),
    CampaignSpec("CMP003", "ShopNest Spring Sale", "ADV002", Decimal("0"), Decimal("6.00"), 60, 0.05, ["PUB001", "PUB002", "PUB003"], [("US", 0.6), ("GB", 0.25), ("DE", 0.15)]),
    CampaignSpec("CMP004", "ShopNest App Install", "ADV002", Decimal("3.50"), Decimal("2.40"), 70, 0.10, ["PUB005", "PUB008", "PUB010"], [("US", 0.5), ("BR", 0.3), ("MX", 0.2)]),
    CampaignSpec("CMP005", "PlayArena Android", "ADV003", Decimal("2.80"), Decimal("1.90"), 55, 0.09, ["PUB005", "PUB006", "PUB008"], [("IN", 0.4), ("ID", 0.3), ("PH", 0.3)]),
    CampaignSpec("CMP006", "PlayArena iOS", "ADV003", Decimal("4.20"), Decimal("3.00"), 35, 0.08, ["PUB006", "PUB008"], [("US", 0.7), ("JP", 0.3)]),
    CampaignSpec("CMP007", "TravelGo Hotels", "ADV004", Decimal("100.00"), Decimal("70.00"), 30, 0.03, ["PUB004", "PUB002"], [("GB", 0.5), ("FR", 0.3), ("ES", 0.2)]),
    CampaignSpec("CMP008", "TravelGo Flights", "ADV004", Decimal("25.00"), Decimal("18.00"), 40, 0.04, ["PUB004", "PUB007", "PUB010"], [("US", 0.6), ("GB", 0.4)]),
    CampaignSpec("CMP009", "StreamMax Annual Plan", "ADV005", Decimal("60.00"), Decimal("42.00"), 30, 0.04, ["PUB005", "PUB009", "PUB010"], [("US", 0.7), ("CA", 0.3)]),
    CampaignSpec("CMP010", "StreamMax Free Trial", "ADV005", Decimal("5.00"), Decimal("3.20"), 50, 0.08, ["PUB009", "PUB001", "PUB002"], [("US", 0.5), ("GB", 0.3), ("AU", 0.2)]),
]

USER_AGENTS = [
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1", "mobile"),
    ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36", "mobile"),
    ("Mozilla/5.0 (Linux; Android 13; SM-S911B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Mobile Safari/537.36", "mobile"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "desktop"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15", "desktop"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:127.0) Gecko/20100101 Firefox/127.0", "desktop"),
    ("Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1", "tablet"),
]
SPIKE_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/120.0 Safari/537.36"

# --- Scenario constants (referenced by tests, docs and the demo script) ---
SCENARIO_CLICKS = {
    "HEALTHY": "CLK101",
    "MISSING_CLICK_ID": "CLK102",
    "DUPLICATE_A": "CLK103",
    "DUPLICATE_B": "CLK104",
    "PUBLISHER_POSTBACK_FAILURE": "CLK105",
    "REVENUE_MISMATCH": "CLK106",
    "DELAYED_POSTBACK": "CLK107",
    "INVALID_TOKEN": "CLK108",
    "CAMPAIGN_MISMATCH": "CLK109",
    "PENDING": "CLK110",
}
UNKNOWN_CLICK_ID = "CLK999999"
DUPLICATE_TXN = "TXN-ADV002-DUP-7781"
CVR_DECLINE_CAMPAIGN = "CMP004"
POSTBACK_BREAK_CAMPAIGN = "CMP001"
POSTBACK_BREAK_START = datetime(2026, 11, 25)
PUBLISHER_FAILURE_PUBLISHER = "PUB003"
PUBLISHER_FAILURE_START = datetime(2026, 11, 27)
TRAFFIC_SPIKE = {"campaign": "CMP008", "publisher": "PUB007", "day": datetime(2026, 11, 25), "clicks": 900}
FAST_CTIT = {"campaign": "CMP010", "publisher": "PUB009"}


class _Ids:
    def __init__(self) -> None:
        self.click = 0
        self.apb = 0
        self.conv = 0
        self.ppb = 0


def _token(rng: random.Random) -> str:
    return "".join(rng.choice("abcdef0123456789") for _ in range(24))


def _masked(token: str) -> str:
    return f"{token[:2]}****{token[-2:]}"


def _pick_weighted(rng: random.Random, items: list[tuple[str, float]]) -> str:
    r, acc = rng.random(), 0.0
    for v, w in items:
        acc += w
        if r <= acc:
            return v
    return items[-1][0]


def _rand_ip(rng: random.Random) -> str:
    return f"{rng.choice([23, 45, 66, 81, 92, 103, 117, 152, 172, 197])}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"


def reset_database() -> None:
    from app.models import entities  # noqa: F401

    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


def is_seeded(db: Session) -> bool:
    return db.scalar(select(Tenant.id).limit(1)) is not None


def seed(db: Session) -> dict:
    """Populate an EMPTY database. Returns row counts."""
    rng = random.Random(SEED)
    ids = _Ids()

    # ---------------- Tenants & users ----------------
    t1 = Tenant(id=1, slug="demo-network", name="Demo Affiliate Network (synthetic)", settings={})
    t2 = Tenant(id=2, slug="northwind", name="Northwind Media (synthetic tenant B)", settings={})
    db.add_all([t1, t2])
    db.flush()
    tenant_by_slug = {"demo-network": 1, "northwind": 2}
    for slug, email, name, role, pw in DEMO_USERS:
        db.add(User(tenant_id=tenant_by_slug[slug], email=email, full_name=name, role=role,
                    password_hash=hash_password(pw, salt=f"demo-{email}")))

    # ---------------- Postback profiles (macro registry) ----------------
    profiles = [
        PostbackProfile(
            id=1, tenant_id=1, name="Generic S2S - curly macros (advertiser)", integration_type="advertiser",
            description="Example advertiser server-to-server profile using {macro} syntax. Replace with your real integration contract.",
            macro_open="{", macro_close="}",
            fields={
                "click_id": {"param": "click_id", "macro": "click_id", "required": True, "kind": "macro"},
                "transaction_id": {"param": "txn_id", "macro": "txn_id", "required": True, "kind": "macro"},
                "amount": {"param": "amount", "macro": "amount", "required": True, "kind": "macro"},
                "status": {"param": "status", "macro": "status", "required": False, "kind": "macro"},
                "currency": {"param": "currency", "macro": "currency", "required": False, "kind": "macro"},
                "security_token": {"param": "security_token", "macro": "", "required": True, "kind": "secret"},
            },
            require_https=True,
        ),
        PostbackProfile(
            id=2, tenant_id=1, name="Bracket macro network (advertiser)", integration_type="advertiser",
            description="Example profile for an integration that uses [MACRO] syntax.",
            macro_open="[", macro_close="]",
            fields={
                "click_id": {"param": "clickid", "macro": "CLICK_ID", "required": True, "kind": "macro"},
                "transaction_id": {"param": "order_id", "macro": "ORDER_ID", "required": True, "kind": "macro"},
                "amount": {"param": "sale_amount", "macro": "SALE_AMOUNT", "required": False, "kind": "macro"},
                "security_token": {"param": "auth", "macro": "", "required": True, "kind": "secret"},
            },
            require_https=True,
        ),
        PostbackProfile(
            id=3, tenant_id=1, name="Publisher postback - default", integration_type="publisher",
            description="Example publisher notification profile: passes the publisher's own click reference back.",
            macro_open="{", macro_close="}",
            fields={
                "click_id": {"param": "click_id", "macro": "sub1", "required": True, "kind": "macro"},
                "transaction_id": {"param": "conv_id", "macro": "conversion_id", "required": False, "kind": "macro"},
                "payout": {"param": "payout", "macro": "payout", "required": True, "kind": "macro"},
                "status": {"param": "status", "macro": "status", "required": False, "kind": "macro"},
            },
            require_https=True,
        ),
        PostbackProfile(
            id=4, tenant_id=2, name="Northwind S2S", integration_type="advertiser",
            description="Tenant B example profile.", macro_open="{", macro_close="}",
            fields={"click_id": {"param": "cid", "macro": "cid", "required": True, "kind": "macro"}},
        ),
    ]
    db.add_all(profiles)
    db.flush()

    # ---------------- Advertisers / publishers / campaigns ----------------
    adv_tokens: dict[str, str] = {}
    adv_by_ext: dict[str, Advertiser] = {}
    for i, (ext, name) in enumerate(ADVERTISERS, start=1):
        tok = _token(rng)
        adv_tokens[ext] = tok
        a = Advertiser(id=i, tenant_id=1, external_id=ext, name=name, postback_profile_id=1 if ext != "ADV004" else 2,
                       txn_uniqueness_scope="advertiser", security_token_masked=_masked(tok))
        adv_by_ext[ext] = a
        db.add(a)
    pub_by_ext: dict[str, Publisher] = {}
    for i, (ext, name) in enumerate(PUBLISHERS, start=1):
        p = Publisher(id=i, tenant_id=1, external_id=ext, name=name,
                      postback_url_template=f"https://{ext.lower()}.example/postback?click_id={{sub1}}&payout={{payout}}&token={_masked(_token(rng))}")
        pub_by_ext[ext] = p
        db.add(p)
    db.flush()
    camp_by_ext: dict[str, Campaign] = {}
    spec_by_ext: dict[str, CampaignSpec] = {}
    cp_id = 0
    for i, spec in enumerate(CAMPAIGNS, start=1):
        c = Campaign(id=i, tenant_id=1, external_id=spec.ext, name=spec.name, advertiser_id=adv_by_ext[spec.adv].id,
                     default_revenue=spec.revenue, default_payout=spec.payout,
                     payout_model="CPS" if spec.revenue == 0 else "CPA")
        camp_by_ext[spec.ext] = c
        spec_by_ext[spec.ext] = spec
        db.add(c)
    db.flush()
    for i, spec in enumerate(CAMPAIGNS, start=1):
        for pub in spec.publishers:
            cp_id += 1
            db.add(CampaignPublisher(id=cp_id, tenant_id=1, campaign_id=i, publisher_id=pub_by_ext[pub].id))
    db.flush()

    clicks: list[dict] = []
    apbs: list[dict] = []
    convs: list[dict] = []
    ppbs: list[dict] = []
    known_clicks: set[str] = set()

    def add_click(click_id: str, spec: CampaignSpec, pub_ext: str, at: datetime, ip: str | None = None,
                  ua: tuple[str, str] | None = None, country: str | None = None, tenant_id: int = 1,
                  campaign_id: int | None = None, publisher_id: int | None = None) -> dict:
        ids.click += 1
        ua = ua or rng.choice(USER_AGENTS)
        row = dict(
            id=ids.click, tenant_id=tenant_id, click_id=click_id,
            campaign_id=campaign_id or camp_by_ext[spec.ext].id, publisher_id=publisher_id or pub_by_ext[pub_ext].id,
            ip=ip or _rand_ip(rng), country=country or _pick_weighted(rng, spec.geos), user_agent=ua[0], device=ua[1],
            sub1=f"{pub_ext}-{rng.randint(10000, 99999)}",
            tracking_link=f"https://track.example/click?campaign={spec.ext}&pub={pub_ext}",
            clicked_at=at,
        )
        clicks.append(row)
        known_clicks.add(click_id)
        return row

    def add_postback(adv_ext: str, campaign_ref: str | None, click_id: str | None, txn: str | None, amount: Decimal | None,
                     status_sent: str | None, conv_time: datetime | None, received: datetime, processing: str,
                     error: str | None = None, token_status: str = "valid", raw_extra: dict | None = None,
                     http_status: int = 200, click_param: str = "click_id") -> dict:
        ids.apb += 1
        params: dict[str, str] = {}
        if click_id is not None:
            params[click_param] = click_id
        params.update(raw_extra or {})
        if txn:
            params["txn_id"] = txn
        if amount is not None:
            params["amount"] = f"{amount:.2f}"
        if status_sent:
            params["status"] = status_sent
        if token_status != "missing":
            params["security_token"] = _masked(adv_tokens[adv_ext]) if token_status == "valid" else "zz****00"
        row = dict(
            id=ids.apb, tenant_id=1, postback_ref=f"APB-{ids.apb:06d}", advertiser_id=adv_by_ext[adv_ext].id,
            campaign_ref=campaign_ref, click_id=click_id if click_param == "click_id" else None, transaction_id=txn,
            amount=amount, currency="USD", status_sent=status_sent,
            raw_query="&".join(f"{k}={v}" for k, v in params.items()), token_status=token_status,
            conversion_time=conv_time, received_at=received, processing_status=processing, error_code=error,
            http_status=http_status, source_ip=f"203.0.113.{10 + adv_by_ext[adv_ext].id}",
        )
        apbs.append(row)
        return row

    def add_conversion(click: dict, spec: CampaignSpec, pub_ext: str, apb: dict | None, txn: str, status: str,
                       revenue: Decimal, payout: Decimal, conv_time: datetime, created: datetime) -> dict:
        ids.conv += 1
        row = dict(
            id=ids.conv, tenant_id=1, conversion_ref=f"CNV-{ids.conv:06d}", click_id=click["click_id"],
            campaign_id=click["campaign_id"], publisher_id=pub_by_ext[pub_ext].id, advertiser_id=adv_by_ext[spec.adv].id,
            advertiser_postback_id=apb["id"] if apb else None, transaction_id=txn, status=status,
            revenue=revenue, payout=payout, currency="USD", goal="default", conversion_time=conv_time, created_at=created,
        )
        convs.append(row)
        return row

    def add_pub_postback(conv: dict, pub_ext: str, at: datetime, ok: bool, http_status: int | None = 200,
                         error: str | None = None, attempts: int = 1) -> None:
        ids.ppb += 1
        ppbs.append(dict(
            id=ids.ppb, tenant_id=1, conversion_id=conv["id"], publisher_id=pub_by_ext[pub_ext].id,
            url_masked=f"https://{pub_ext.lower()}.example/postback?click_id={conv['click_id']}&payout={conv['payout']:.2f}&token=**masked**",
            status="success" if ok else "failed", http_status=http_status, attempts=attempts, error_message=error,
            response_ms=rng.randint(40, 400) if ok else rng.choice([5000, 10000, 812]), sent_at=at,
        ))

    def publisher_delivery(conv: dict, pub_ext: str, at: datetime) -> None:
        if conv["status"] == "rejected":
            return
        if pub_ext == PUBLISHER_FAILURE_PUBLISHER and at >= PUBLISHER_FAILURE_START:
            err = rng.choice([(500, "Publisher endpoint returned HTTP 500 Internal Server Error"),
                              (None, "Connection timed out after 10s")])
            add_pub_postback(conv, pub_ext, at + timedelta(seconds=3), False, err[0], err[1], attempts=3)
        elif rng.random() < 0.004:
            add_pub_postback(conv, pub_ext, at + timedelta(seconds=2), False, 404, "Publisher endpoint returned HTTP 404")
        else:
            add_pub_postback(conv, pub_ext, at + timedelta(seconds=2), True)

    # ---------------- Background traffic & conversions ----------------
    txn_counter = 0
    for day_idx in range(DAYS):
        day = DATA_START + timedelta(days=day_idx)
        for spec in CAMPAIGNS:
            n = max(1, int(round(spec.clicks_per_day * rng.uniform(0.85, 1.15))))
            cvr = spec.cvr
            if spec.ext == CVR_DECLINE_CAMPAIGN and day >= DATA_END - timedelta(days=6, hours=23, minutes=59):
                cvr *= 0.15  # Scenario 4: stable clicks, conversions collapse in the last 7 days
            for _ in range(n):
                pub = rng.choice(spec.publishers)
                at = day + timedelta(seconds=rng.randint(0, 86399))
                c = add_click(f"CLK{100000 + ids.click + 1}", spec, pub, at)
                if rng.random() >= cvr:
                    continue
                if spec.ext == FAST_CTIT["campaign"] and pub == FAST_CTIT["publisher"]:
                    delay = timedelta(seconds=rng.randint(2, 6))  # unusual click-to-conversion timing
                else:
                    delay = timedelta(seconds=int(min(rng.lognormvariate(7.2, 1.2), 6 * 86400)) + 30)
                conv_time = at + delay
                if conv_time > DATA_END:
                    continue
                received = conv_time + timedelta(seconds=rng.randint(1, 90))
                txn_counter += 1
                txn = f"TXN-{spec.adv}-{txn_counter:05d}"
                amount = spec.revenue if spec.revenue > 0 else Decimal(rng.randint(2000, 20000)) / 100
                if spec.ext == POSTBACK_BREAK_CAMPAIGN and received >= POSTBACK_BREAK_START:
                    # Scenario 1 (cluster): advertiser integration changed - click id now arrives in 'p1'
                    add_postback(spec.adv, spec.ext, c["click_id"], txn, amount, "approved", conv_time, received,
                                 "rejected", error="missing_click_id", click_param="p1", http_status=400)
                    continue
                r = rng.random()
                if r < 0.06:
                    status = "rejected"
                elif conv_time > DATA_END - timedelta(days=5):
                    status = "pending" if r < 0.45 else "approved"
                else:
                    status = "pending" if r < 0.09 else "approved"
                apb = add_postback(spec.adv, spec.ext, c["click_id"], txn, amount, status, conv_time, received, "accepted")
                revenue = amount if spec.revenue == 0 else spec.revenue
                payout = spec.payout if spec.revenue > 0 else (revenue * Decimal("0.6")).quantize(Decimal("0.01"))
                conv = add_conversion(c, spec, pub, apb, txn, status, revenue, payout, conv_time, received)
                publisher_delivery(conv, pub, received)

    # ---------------- Scenario 10: abnormal traffic spike ----------------
    sp = TRAFFIC_SPIKE
    spike_ips = [f"185.220.101.{i}" for i in range(10, 40)]
    for k in range(sp["clicks"]):
        at = sp["day"] + timedelta(hours=2, seconds=int(k * 7200 / sp["clicks"]) + rng.randint(0, 5))
        add_click(f"CLK{100000 + ids.click + 1}", spec_by_ext[sp["campaign"]], sp["publisher"], at,
                  ip=rng.choice(spike_ips), ua=(SPIKE_UA, "desktop"), country="VN")

    # ---------------- Scenario clicks (fixed) ----------------
    def scenario_click(cid: str, camp: str, pub: str, at: datetime) -> dict:
        return add_click(cid, spec_by_ext[camp], pub, at, ip="198.51.100.27", ua=USER_AGENTS[0])

    # CLK101 healthy end-to-end
    s = spec_by_ext["CMP001"]
    c = scenario_click("CLK101", "CMP001", "PUB001", datetime(2026, 11, 20, 10, 0, 0))
    t, r = datetime(2026, 11, 20, 10, 42, 0), datetime(2026, 11, 20, 10, 42, 9)
    apb = add_postback("ADV001", "CMP001", "CLK101", "TXN-ADV001-90101", s.revenue, "approved", t, r, "accepted")
    conv = add_conversion(c, s, "PUB001", apb, "TXN-ADV001-90101", "approved", s.revenue, s.payout, t, r)
    add_pub_postback(conv, "PUB001", r + timedelta(seconds=2), True)

    # CLK102 missing click id (Scenario 1) - click id delivered in wrong parameter 'p1'
    c = scenario_click("CLK102", "CMP001", "PUB001", datetime(2026, 11, 28, 9, 15, 0))
    add_postback("ADV001", "CMP001", "CLK102", "TXN-ADV001-90102", s.revenue, "approved",
                 datetime(2026, 11, 28, 10, 2, 0), datetime(2026, 11, 28, 10, 2, 4), "rejected",
                 error="missing_click_id", click_param="p1", http_status=400)

    # CLK103/CLK104 duplicate transaction (Scenario 2)
    s3 = spec_by_ext["CMP003"]
    for cid, at, conv_at in (("CLK103", datetime(2026, 11, 22, 14, 0), datetime(2026, 11, 22, 14, 20)),
                             ("CLK104", datetime(2026, 11, 22, 15, 30), datetime(2026, 11, 22, 16, 5))):
        c = scenario_click(cid, "CMP003", "PUB002", at)
        rec = conv_at + timedelta(seconds=5)
        apb = add_postback("ADV002", "CMP003", cid, DUPLICATE_TXN, Decimal("89.90"), "approved", conv_at, rec, "accepted")
        conv = add_conversion(c, s3, "PUB002", apb, DUPLICATE_TXN, "approved", Decimal("89.90"), Decimal("6.00"), conv_at, rec)
        add_pub_postback(conv, "PUB002", rec + timedelta(seconds=2), True)

    # CLK105 publisher postback failure (Scenario 3)
    s2 = spec_by_ext["CMP002"]
    c = scenario_click("CLK105", "CMP002", "PUB003", datetime(2026, 11, 28, 11, 0))
    t, r = datetime(2026, 11, 28, 11, 25), datetime(2026, 11, 28, 11, 25, 6)
    apb = add_postback("ADV001", "CMP002", "CLK105", "TXN-ADV001-90105", s2.revenue, "approved", t, r, "accepted")
    conv = add_conversion(c, s2, "PUB003", apb, "TXN-ADV001-90105", "approved", s2.revenue, s2.payout, t, r)
    add_pub_postback(conv, "PUB003", r + timedelta(seconds=3), False, 500,
                     "Publisher endpoint returned HTTP 500 Internal Server Error", attempts=3)

    # CLK106 revenue mismatch (Scenario 5): advertiser reports 120.00, platform booked campaign default 100.00
    s7 = spec_by_ext["CMP007"]
    c = scenario_click("CLK106", "CMP007", "PUB004", datetime(2026, 11, 19, 8, 30))
    t, r = datetime(2026, 11, 19, 9, 10), datetime(2026, 11, 19, 9, 10, 3)
    apb = add_postback("ADV004", "CMP007", "CLK106", "TXN-ADV004-90106", Decimal("120.00"), "approved", t, r, "accepted")
    conv = add_conversion(c, s7, "PUB004", apb, "TXN-ADV004-90106", "approved", s7.revenue, s7.payout, t, r)
    add_pub_postback(conv, "PUB004", r + timedelta(seconds=2), True)

    # CLK107 delayed postback (Scenario 6): ~74.5h between conversion and receipt
    s9 = spec_by_ext["CMP009"]
    c = scenario_click("CLK107", "CMP009", "PUB005", datetime(2026, 11, 18, 13, 0))
    t, r = datetime(2026, 11, 18, 14, 0), datetime(2026, 11, 21, 16, 30)
    apb = add_postback("ADV005", "CMP009", "CLK107", "TXN-ADV005-90107", s9.revenue, "approved", t, r, "accepted")
    conv = add_conversion(c, s9, "PUB005", apb, "TXN-ADV005-90107", "approved", s9.revenue, s9.payout, t, r)
    add_pub_postback(conv, "PUB005", r + timedelta(seconds=2), True)

    # CLK108 invalid security token (Scenario 7)
    c = scenario_click("CLK108", "CMP006", "PUB006", datetime(2026, 11, 26, 18, 0))
    add_postback("ADV003", "CMP006", "CLK108", "TXN-ADV003-90108", Decimal("4.20"), "approved",
                 datetime(2026, 11, 26, 18, 40), datetime(2026, 11, 26, 18, 40, 2), "rejected",
                 error="invalid_security_token", token_status="invalid", http_status=403)

    # Scenario 8: postback references a click id that does not exist
    add_postback("ADV004", "CMP007", UNKNOWN_CLICK_ID, "TXN-ADV004-90199", Decimal("100.00"), "approved",
                 datetime(2026, 11, 24, 7, 5), datetime(2026, 11, 24, 7, 5, 4), "rejected",
                 error="unknown_click_id", http_status=404)

    # CLK109 campaign mapping mismatch (Scenario 9): click on CMP005, advertiser reports CMP006
    s5 = spec_by_ext["CMP005"]
    c = scenario_click("CLK109", "CMP005", "PUB008", datetime(2026, 11, 23, 12, 0))
    t, r = datetime(2026, 11, 23, 12, 30), datetime(2026, 11, 23, 12, 30, 2)
    apb = add_postback("ADV003", "CMP006", "CLK109", "TXN-ADV003-90109", Decimal("4.20"), "approved", t, r, "accepted",
                       raw_extra={"offer": "CMP006"})
    conv = add_conversion(c, s5, "PUB008", apb, "TXN-ADV003-90109", "approved", s5.revenue, s5.payout, t, r)
    add_pub_postback(conv, "PUB008", r + timedelta(seconds=2), True)

    # CLK110 pending conversion
    s10 = spec_by_ext["CMP010"]
    c = scenario_click("CLK110", "CMP010", "PUB001", datetime(2026, 11, 29, 20, 0))
    t, r = datetime(2026, 11, 29, 20, 45), datetime(2026, 11, 29, 20, 45, 3)
    apb = add_postback("ADV005", "CMP010", "CLK110", "TXN-ADV005-90110", s10.revenue, "pending", t, r, "accepted")
    add_conversion(c, s10, "PUB001", apb, "TXN-ADV005-90110", "pending", s10.revenue, s10.payout, t, r)

    db.bulk_insert_mappings(Click, clicks)
    db.bulk_insert_mappings(AdvertiserPostback, apbs)
    db.bulk_insert_mappings(Conversion, convs)
    db.bulk_insert_mappings(PublisherPostback, ppbs)
    db.flush()

    _seed_tenant_b(db)
    db.commit()
    rebuild_campaign_metrics(db, 1)
    rebuild_campaign_metrics(db, 2)
    db.commit()
    counts = {"clicks": len(clicks), "advertiser_postbacks": len(apbs), "conversions": len(convs), "publisher_postbacks": len(ppbs)}
    log.info("Seeded synthetic data: %s", counts)
    return counts


def _seed_tenant_b(db: Session) -> None:
    """Small tenant B dataset that deliberately REUSES external IDs (CMP001, CLK102) to prove isolation."""
    db.add(Advertiser(id=100, tenant_id=2, external_id="ADV001", name="Northwind Advertiser", postback_profile_id=4,
                      txn_uniqueness_scope="advertiser"))
    db.add(Publisher(id=100, tenant_id=2, external_id="PUB001", name="Northwind Publisher"))
    db.flush()
    db.add(Campaign(id=100, tenant_id=2, external_id="CMP001", name="Northwind Private Campaign", advertiser_id=100,
                    default_revenue=Decimal("9.00"), default_payout=Decimal("5.00")))
    db.flush()
    db.add(CampaignPublisher(id=1000, tenant_id=2, campaign_id=100, publisher_id=100))
    base = datetime(2026, 11, 20, 12, 0)
    for i in range(5):
        db.add(Click(tenant_id=2, click_id="CLK102" if i == 0 else f"NW-CLK-{i}", campaign_id=100, publisher_id=100,
                     ip=f"10.0.0.{i + 1}", country="DE", user_agent=USER_AGENTS[3][0], device="desktop",
                     clicked_at=base + timedelta(hours=i)))
    db.flush()


def export_demo_csvs(db: Session, out_dir: Path | None = None) -> Path:
    """Export tenant-1 synthetic data + reconciliation sample files to demo_data/."""
    from app.services.reconciliation import build_sample_datasets

    out = out_dir or (PROJECT_ROOT / "demo_data")
    out.mkdir(parents=True, exist_ok=True)

    def dump(name: str, header: list[str], rows) -> None:
        with open(out / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            for row in rows:
                w.writerow([csv_safe(v) for v in row])

    camps = {c.id: c for c in db.scalars(select(Campaign).where(Campaign.tenant_id == 1))}
    advs = {a.id: a for a in db.scalars(select(Advertiser).where(Advertiser.tenant_id == 1))}
    pubs = {p.id: p for p in db.scalars(select(Publisher).where(Publisher.tenant_id == 1))}
    dump("campaigns.csv", ["campaign_id", "name", "advertiser_id", "payout_model", "default_revenue", "default_payout", "currency"],
         ([c.external_id, c.name, advs[c.advertiser_id].external_id, c.payout_model, c.default_revenue, c.default_payout, c.currency] for c in camps.values()))
    dump("clicks.csv", ["click_id", "campaign_id", "publisher_id", "clicked_at", "ip", "country", "device", "user_agent"],
         ([k.click_id, camps[k.campaign_id].external_id, pubs[k.publisher_id].external_id, k.clicked_at.isoformat(), k.ip, k.country, k.device, k.user_agent]
          for k in db.scalars(select(Click).where(Click.tenant_id == 1).order_by(Click.id))))
    dump("conversions.csv", ["conversion_id", "transaction_id", "click_id", "campaign_id", "publisher_id", "advertiser_id", "status", "revenue", "payout", "currency", "conversion_time", "recorded_at"],
         ([v.conversion_ref, v.transaction_id, v.click_id, camps[v.campaign_id].external_id, pubs[v.publisher_id].external_id, advs[v.advertiser_id].external_id,
           v.status, v.revenue, v.payout, v.currency, v.conversion_time.isoformat(), v.created_at.isoformat()]
          for v in db.scalars(select(Conversion).where(Conversion.tenant_id == 1).order_by(Conversion.id))))
    dump("advertiser_postbacks.csv", ["postback_ref", "advertiser_id", "campaign_ref", "click_id", "transaction_id", "amount", "status_sent", "token_status", "processing_status", "error_code", "conversion_time", "received_at", "raw_query_masked"],
         ([p.postback_ref, advs[p.advertiser_id].external_id, p.campaign_ref, p.click_id, p.transaction_id, p.amount, p.status_sent, p.token_status, p.processing_status, p.error_code,
           p.conversion_time.isoformat() if p.conversion_time else "", p.received_at.isoformat(), p.raw_query]
          for p in db.scalars(select(AdvertiserPostback).where(AdvertiserPostback.tenant_id == 1).order_by(AdvertiserPostback.id))))
    dump("publisher_postbacks.csv", ["id", "conversion_id", "publisher_id", "status", "http_status", "attempts", "error_message", "sent_at", "url_masked"],
         ([p.id, p.conversion_id, pubs[p.publisher_id].external_id, p.status, p.http_status, p.attempts, p.error_message, p.sent_at.isoformat(), p.url_masked]
          for p in db.scalars(select(PublisherPostback).where(PublisherPostback.tenant_id == 1).order_by(PublisherPostback.id))))

    adv_rows, plat_rows = build_sample_datasets(db, 1)
    rec_dir = out / "reconciliation"
    rec_dir.mkdir(exist_ok=True)
    for name, rows in (("advertiser_conversions.csv", adv_rows), ("platform_conversions.csv", plat_rows)):
        with open(rec_dir / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            for row in rows:
                w.writerow({k: csv_safe(v) for k, v in row.items()})
    return out


def reset_and_seed(export: bool = True) -> dict:
    from app.database.session import SessionLocal

    reset_database()
    db = SessionLocal()
    try:
        counts = seed(db)
        if export:
            export_demo_csvs(db)
        return counts
    finally:
        db.close()


__all__ = ["seed", "reset_and_seed", "is_seeded", "export_demo_csvs", "DATA_END", "SCENARIO_CLICKS"]
