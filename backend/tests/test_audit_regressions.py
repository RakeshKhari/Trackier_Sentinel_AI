"""Regression tests for defects reproduced in the independent QA audit."""
import time

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.entities import Anomaly
from app.services.reconciliation import CSVValidationError, parse_csv, reconcile


def test_non_ascii_token_is_401_not_500(client):
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.é".encode("latin-1")}).status_code == 401


def test_csv_parser_errors_are_validation_errors():
    import pytest

    for bad in (b"transaction_id,revenue\nT1,\"" + b"x" * 70000 + b"\"\n",   # field larger than limit
                b"transaction_id,revenue\nT1,1\rT2,2\n\"unterminated",
                b"transaction_id,revenue,Revenue\nT1,10,\n"):                       # duplicate case-variant header
        with pytest.raises(CSVValidationError):
            parse_csv(bad, "advertiser", 100)


def test_extreme_decimal_exponents_rejected():
    import pytest

    for v in (b"1e900000000", b"1e999999", b"123456789012345678"):
        with pytest.raises(CSVValidationError, match="valid decimal"):
            parse_csv(b"transaction_id,revenue\nT1," + v + b"\n", "advertiser", 10)


def test_timezone_offsets_are_converted_to_utc():
    rows = parse_csv(b"transaction_id,revenue,conversion_time\nT1,1,2026-11-15T12:00:00+05:30\n", "advertiser", 10)
    assert rows[0]["conversion_time"].hour == 6 and rows[0]["conversion_time"].minute == 30


def test_duplicate_platform_rows_prefer_approved(repo, thresholds):
    adv = parse_csv(b"transaction_id,revenue\nT1,10\n", "advertiser", 10)
    plat = parse_csv(b"transaction_id,status,revenue\nT1,rejected,10\nT1,approved,10\n", "platform", 10)
    s = reconcile(adv, plat, repo, thresholds).summary
    assert s["matched_approved"] == 1 and s["discrepancy"] == 0


def test_upload_with_bad_csv_returns_422(client, analyst):
    r = client.post("/api/v1/reconciliation/run", headers=analyst,
                    files={"advertiser_file": ("a.csv", b"transaction_id,revenue\nT1,1e900000000\n", "text/csv"),
                           "platform_file": ("p.csv", b"transaction_id,status,revenue\nT1,approved,1\n", "text/csv")})
    assert r.status_code == 422


def test_anonymous_flood_cannot_exhaust_user_budget(client, analyst, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_ai_per_minute", 3)
    for _ in range(5):
        client.post("/api/v1/postbacks/validate", json={"url": "https://x"})  # unauthenticated -> 401 / anon bucket
    r = client.post("/api/v1/postbacks/validate", headers=analyst, json={"url": "https://x.example/p?a=1", "explain": False})
    assert r.status_code == 200


def test_rate_limit_is_per_user(client, analyst, admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_ai_per_minute", 2)
    body = {"url": "https://x.example/p?a=1", "explain": False}
    assert [client.post("/api/v1/postbacks/validate", headers=analyst, json=body).status_code for _ in range(3)] == [200, 200, 429]
    assert client.post("/api/v1/postbacks/validate", headers=admin, json=body).status_code == 200


def test_login_timing_does_not_reveal_unknown_emails(client):
    def t(email):
        start = time.perf_counter()
        client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
        return time.perf_counter() - start
    unknown = min(t("nobody@nowhere.test") for _ in range(3))
    known = min(t("viewer@demo.sentinel") for _ in range(3))
    assert unknown > known * 0.5  # both run PBKDF2


def test_dashboard_get_does_not_write(client, viewer, db):
    before = db.scalar(select(func.max(Anomaly.id)))
    client.get("/api/v1/dashboard/overview", headers=viewer)
    db.expire_all()
    assert db.scalar(select(func.max(Anomaly.id))) == before


def test_tenant_with_insufficient_data(client, tenant_b):
    k = client.get("/api/v1/dashboard/overview", headers=tenant_b).json()["kpis"]
    assert k["overall_tracking_health"] is None  # no longer a misleading 100/100
    camp = client.get("/api/v1/campaigns", headers=tenant_b).json()["items"][0]
    assert camp["status"] == "insufficient_data" and camp["health_score"] is None
    rep = client.get("/api/v1/traffic/report", headers=tenant_b).json()
    assert rep["segments"][0]["classification"] == "Insufficient data"
    pb = client.get("/api/v1/postbacks/failed", headers=tenant_b).json()
    assert "None%" not in pb["summary"]


def test_traffic_report_readonly_for_viewer(client, viewer):
    r = client.get("/api/v1/traffic/report?campaign_id=CMP008", headers=viewer)
    assert r.status_code == 200 and r.json()["segments"][0]["classification"] == "High-risk pattern"
    assert all("flagged_clicks" in d for d in r.json()["daily_clicks"])
    assert client.get("/api/v1/attribution/clicks?start=2026-11-20T00:00:00&end=2026-11-10T00:00:00", headers=viewer).status_code == 422


def test_suggestions_are_tenant_specific(client, analyst, tenant_b):
    a = client.get("/api/v1/ai/suggestions", headers=analyst).json()
    assert any("CMP001" in q for q in a["questions"]) and any("PUB003" in q for q in a["questions"])
    b = client.get("/api/v1/ai/suggestions", headers=tenant_b).json()
    assert not any(x in q for q in b["questions"] for x in ("PUB003", "CMP004"))
    assert all(e["click_id"] in ("CLK102", "NW-CLK-1", "NW-CLK-2", "NW-CLK-3", "NW-CLK-4") for e in b["example_clicks"])
