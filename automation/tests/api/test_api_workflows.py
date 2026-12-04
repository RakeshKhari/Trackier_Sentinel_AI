"""API workflow tests against the local demo backend (synthetic data)."""
import pytest

pytestmark = pytest.mark.api


def test_health(api):
    r = api.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_login_rejects_bad_password(api):
    r = api.post("/auth/login", json={"email": "analyst@demo.sentinel", "password": "wrong"})
    assert r.status_code == 401


def test_campaign_list_and_health(api):
    camps = api.get("/campaigns").json()
    assert camps["total"] >= 10
    h = api.get("/campaigns/CMP004/health").json()
    assert any(a["code"] == "CVR_DECLINE" for a in h["anomalies"])


def test_click_attribution_lifecycle(api):
    inv = api.post("/attribution/investigate", json={"click_id": "CLK102"}).json()
    assert inv["issue_category"] == "Missing click ID in advertiser postback"
    healthy = api.get("/attribution/CLK101").json()
    assert healthy["issues"] == []


def test_postback_validation(api):
    v = api.post("/postbacks/validate", json={"url": "https://network.example/conversion?click_id={p1}&amount={amount}", "profile_id": 1, "explain": False}).json()
    assert v["validation"]["valid"] is False


def test_publisher_postback_failure_detected(api):
    inv = api.post("/ai/chat", json={"message": "Why is publisher PUB003 not receiving postbacks?"}).json()["investigation"]
    assert inv["issues"][0]["code"] == "PUBLISHER_POSTBACK_FAILED"


def test_reconciliation_sample(api):
    r = api.post("/reconciliation/run", data={"use_sample": "true"}).json()
    s = r["summary"]
    assert sum(b["count"] for b in s["breakdown"]) == s["discrepancy"]


def test_revenue_and_payout_values_are_decimal_strings(api):
    h = api.get("/campaigns/CMP007/health").json()
    assert isinstance(h["totals"]["revenue"], str) and "." in h["totals"]["revenue"]


def test_tenant_b_low_data_paths_do_not_error():
    from utilities.api_client import ApiClient

    b = ApiClient().login("admin@northwind.sentinel", "Northwind@123")
    assert b.get("/reconciliation/samples/advertiser").status_code == 404
    assert b.get("/traffic/report").json()["segments"][0]["classification"] == "Insufficient data"
    assert b.get("/dashboard/overview").json()["kpis"]["overall_tracking_health"] is None


def test_root_cause_reasons_over_correlations(api):
    inv = api.post("/attribution/investigate", json={"click_id": "CLK108"}).json()
    assert any(c["id"].startswith("corr:token") for c in inv["correlations"])
    top = inv["root_cause"]["probable_causes"][0]
    assert "single sender" in top["cause"].lower() and top["rationale"]
