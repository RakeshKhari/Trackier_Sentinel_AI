"""API, authentication, RBAC, tenant isolation, rate limiting, error handling, audit."""
from app.core.config import get_settings
from app.core.masking import mask_url
from app.core.security import decode_token


def test_health_public(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["ai_mode"] == "demo"


def test_login_and_bad_credentials(client):
    r = client.post("/api/v1/auth/login", json={"email": "analyst@demo.sentinel", "password": "nope"})
    assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": "ANALYST@demo.sentinel", "password": "Analyst@123"})
    assert r.status_code == 200
    assert decode_token(r.json()["access_token"])["role"] == "analyst"


def test_protected_routes_require_token(client):
    for path in ("/api/v1/dashboard/overview", "/api/v1/campaigns", "/api/v1/investigations", "/api/v1/attribution/CLK102"):
        assert client.get(path).status_code == 401
    assert client.get("/api/v1/campaigns", headers={"Authorization": "Bearer abc.def"}).status_code == 401


def test_tampered_token_rejected(client, analyst):
    token = analyst["Authorization"].split()[1]
    payload, sig = token.split(".")
    bad = payload[:-2] + ("AA" if payload[-2:] != "AA" else "BB") + "." + sig
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_rbac(client, viewer, analyst, admin):
    assert client.get("/api/v1/campaigns", headers=viewer).status_code == 200
    assert client.post("/api/v1/ai/chat", headers=viewer, json={"message": "hi"}).status_code == 403
    assert client.put("/api/v1/settings/thresholds", headers=analyst, json={}).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=analyst).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=admin).status_code == 200


def test_tenant_isolation(client, analyst, tenant_b):
    # Tenant B re-uses external IDs CMP001/CLK102 but must only ever see its own records
    b = client.get("/api/v1/attribution/CLK102", headers=tenant_b).json()
    assert b["entities"]["campaign_name"] == "Northwind Private Campaign"
    assert b["metrics"]["postbacks_found"] == 0
    a = client.get("/api/v1/attribution/CLK102", headers=analyst).json()
    assert a["entities"]["campaign_name"] == "FinSave Credit Card - US"
    camps_b = client.get("/api/v1/campaigns", headers=tenant_b).json()
    assert [c["campaign_id"] for c in camps_b["items"]] == ["CMP001"] and camps_b["total"] == 1
    inv = client.post("/api/v1/attribution/investigate", headers=analyst, json={"click_id": "CLK102"}).json()
    assert client.get(f"/api/v1/investigations/{inv['id']}", headers=tenant_b).status_code == 404
    assert client.get(f"/api/v1/investigations/{inv['id']}", headers=analyst).status_code == 200
    assert all(i["id"] != inv["id"] for i in client.get("/api/v1/investigations", headers=tenant_b).json()["items"])


def test_validation_errors_do_not_echo_input(client, analyst):
    r = client.post("/api/v1/attribution/investigate", headers=analyst, json={"click_id": "<script>alert(1)</script>"})
    assert r.status_code == 422
    assert "<script>" not in r.text
    assert client.post("/api/v1/attribution/investigate", headers=analyst, json={}).status_code == 422


def test_rate_limiting(client, analyst, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_ai_per_minute", 2)
    codes = [client.post("/api/v1/ai/chat", headers=analyst, json={"message": "help"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_dashboard_metrics_come_from_data(client, viewer, db):
    from sqlalchemy import func, select

    from app.models.entities import Click, Conversion

    k = client.get("/api/v1/dashboard/overview", headers=viewer).json()["kpis"]
    assert k["clicks_analyzed"] == db.scalar(select(func.count()).select_from(Click).where(Click.tenant_id == 1))
    assert k["conversions_analyzed"] == db.scalar(select(func.count()).select_from(Conversion).where(Conversion.tenant_id == 1))
    assert k["campaigns_monitored"] == 10 and k["duplicate_transactions"] == 1


def test_investigation_history_pagination_and_filters(client, analyst):
    for cid in ("CLK101", "CLK105"):
        client.post("/api/v1/attribution/investigate", headers=analyst, json={"click_id": cid})
    page = client.get("/api/v1/investigations?page=1&page_size=1", headers=analyst).json()
    assert len(page["items"]) == 1 and page["total"] >= 2
    hits = client.get("/api/v1/investigations?q=CLK105", headers=analyst).json()["items"]
    assert hits and all("CLK105" in (h["query"] + h["title"] + (h["entity_id"] or "")) for h in hits)
    detail = client.get(f"/api/v1/investigations/{hits[0]['id']}", headers=analyst).json()
    assert detail["root_cause"]["confirmed_facts"]


def test_profiles_admin_only_and_validation(client, analyst, admin):
    body = {"name": "Test profile", "integration_type": "advertiser", "fields": {"click_id": {"param": "cid", "macro": "cid", "required": True}}}
    assert client.post("/api/v1/postbacks/profiles", headers=analyst, json=body).status_code == 403
    r = client.post("/api/v1/postbacks/profiles", headers=admin, json=body)
    assert r.status_code == 201
    assert client.post("/api/v1/postbacks/profiles", headers=admin, json=body).status_code == 409
    bad = {**body, "name": "x2", "fields": {"click_id": {"param": "c id;drop", "macro": "x"}}}
    assert client.post("/api/v1/postbacks/profiles", headers=admin, json=bad).status_code == 422


def test_threshold_update_and_audit(client, admin):
    cur = client.get("/api/v1/settings", headers=admin).json()["thresholds"]
    r = client.put("/api/v1/settings/thresholds", headers=admin, json={**cur, "postback_delay_window_hours": 48})
    assert r.status_code == 200 and r.json()["postback_delay_window_hours"] == 48
    client.put("/api/v1/settings/thresholds", headers=admin, json=cur)
    logs = client.get("/api/v1/audit-logs?action=settings", headers=admin).json()["items"]
    assert logs and logs[0]["action"] == "settings.thresholds.update"
    assert client.put("/api/v1/settings/thresholds", headers=admin, json={**cur, "spike_zscore": 999}).status_code == 422


def test_postback_validate_endpoint_masks_secret(client, analyst):
    url = "https://n.example/c?click_id={click_id}&txn_id={txn_id}&amount={amount}&security_token=SUPERSECRETTOKEN42"
    r = client.post("/api/v1/postbacks/validate", headers=analyst, json={"url": url, "profile_id": 1})
    assert r.status_code == 200
    assert "SUPERSECRETTOKEN42" not in r.text
    assert client.post("/api/v1/postbacks/validate", headers=analyst, json={"url": url, "profile_id": 4}).status_code == 404  # other tenant's profile


def test_mask_url_helper():
    assert "secret" not in mask_url("https://x/y?token=secretvalue&a=1")


def test_security_headers(client):
    r = client.get("/api/v1/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Request-ID"]


def test_campaign_endpoints(client, viewer, analyst):
    camps = client.get("/api/v1/campaigns?status=critical", headers=viewer).json()["items"]
    assert {"CMP004"} <= {c["campaign_id"] for c in camps}
    h = client.get("/api/v1/campaigns/CMP004/health", headers=viewer).json()
    assert h["anomalies"][0]["code"] in ("CVR_DECLINE", "CONVERSIONS_DROP") and h["daily"]
    assert client.get("/api/v1/campaigns/CMP404/health", headers=viewer).status_code == 404
    inv = client.post("/api/v1/campaigns/CMP001/investigate", headers=analyst).json()
    assert any(i["code"] == "MISSING_CLICK_ID" for i in inv["issues"])


def test_click_search(client, viewer):
    r = client.get("/api/v1/attribution/clicks?outcome=rejected_postback&campaign_id=CMP001", headers=viewer).json()
    assert r["total"] >= 1 and all(i["outcome"] == "rejected_postback" for i in r["items"])
    assert r["items"][0]["click_id"] == "CLK102"


def test_traffic_endpoint(client, analyst):
    r = client.post("/api/v1/traffic/analyze", headers=analyst, json={"campaign_id": "CMP008"}).json()
    assert r["report"]["segments"][0]["classification"] == "High-risk pattern"
    assert client.post("/api/v1/traffic/analyze", headers=analyst, json={"campaign_id": "CMP404"}).status_code == 404
