"""Trackier read-only import against an in-process fake of the Trackier Admin API v2.

Response shapes and pagination styles follow Trackier's official OpenAPI spec (github.com/trackier/api-docs):
lastId (advertisers/publishers/campaigns), page+limit (conversions, postback logs), pageToken (clicks report).
"""
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.agents.intent_classifier import extract_entities
from app.core.data_source import get_data_source
from app.integrations.trackier.client import TrackierAPIError, TrackierClient
from app.integrations.trackier.importer import ensure_tenant, import_network
from app.repositories.tracking import TrackingRepository
from app.core.tenant_settings import TenantThresholds
from app.services.attribution import AttributionEngine

KEY = "test-key-SHOULD-NEVER-LEAK"
C1, C2, C3 = "6201b350f2960303437bbfb2", "6201b350f2960303437bbfb3", "6201b350f2960303437bbfb4"


class FakeTrackier:
    def __init__(self, status: int = 200):
        self.calls: list[str] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.headers["x-api-key"] == KEY
        path, q = request.url.path, parse_qs(urlsplit(str(request.url)).query)
        self.calls.append(path)
        if self.status != 200:
            return httpx.Response(self.status, json={"success": False})
        page = int(q.get("page", ["1"])[0])
        if path == "/v2/advertisers":
            rows = [] if q.get("lastId") else [{"id": 11, "name": "Acme", "company": "Acme Ltd"}]
            return httpx.Response(200, json={"advertisers": rows, "lastId": 11 if rows else None})
        if path == "/v2/publishers":
            if q.get("lastId") == ["21"]:
                return httpx.Response(200, json={"publishers": [{"id": 22, "name": "Beta Media"}], "lastId": 22})
            if q.get("lastId") == ["22"]:
                return httpx.Response(200, json={"publishers": []})
            return httpx.Response(200, json={"publishers": [{"id": 21, "name": "Alpha Ads"}], "lastId": 21})
        if path == "/v2/campaigns":
            rows = [] if q.get("lastId") else [{"id": 23600, "advertiserId": 11, "title": "Acme App Install", "currency": "USD", "commModel": "CPA", "status": "active"}]
            return httpx.Response(200, json={"campaigns": rows, "lastId": 23600 if rows else None})
        if path == "/v2/reports/clicks":
            assert "campaign_id" in q["fields[]"] and q["zone"] == ["UTC"]
            base = {"campaign_id": 23600, "ipaddr": "78.183.154.148", "country": "TR", "ua": "Mozilla/5.0 (Linux; Android 11)", "is_bot": 0}
            if not q.get("pageToken"):
                return httpx.Response(200, json={"clicks": [{**base, "id": C1, "publisher_id": 21, "created": "2026-11-20 10:00:00"},
                                                            {**base, "id": C2, "publisher_id": 22, "created": "2026-11-20 11:00:00"}],
                                                 "nextPageToken": "t2", "hasNextPage": True})
            return httpx.Response(200, json={"clicks": [{**base, "id": C3, "publisher_id": 21, "created": "2026-11-20 12:00:00"}], "hasNextPage": False})
        if path == "/v2/network/conversions":
            rows = [{"id": "663df234427d5005192f60c2", "click_id": C1, "txn_id": "ORD-1", "status": "approved", "revenue": 12.5, "payout": 9,
                     "currency": "USD", "goal_name": "install", "created": "2026-11-20 10:30:00", "campaign_id": 23600, "publisher_id": 21, "advertiser_id": 11},
                    {"id": "663df23400783605108b8a68", "click_id": C2, "txn_id": "ORD-1", "status": "cancelled", "revenue": 12.5, "payout": 9,
                     "currency": "USD", "created": "2026-11-20 11:20:00", "campaign_id": 23600, "publisher_id": 22, "advertiser_id": 11}]
            return httpx.Response(200, json={"conversions": rows if page == 1 else [], "pagination": {"currentPage": page, "total": 2}})
        if path == "/v2/network/postbacklogs":
            rows = [{"error": "INVALID_CLICK_ID", "click_id": "CHKR20250921A381960014", "created": "2026-11-21T10:08:52.000Z",
                     "url": "/acquisition?click_id=CHKR20250921A381960014&security_token=SUPERSECRETTOKEN&txn_id=ORD-9&sale_amount=10", "campaign": "(ID: 23600) Acme App Install"},
                    {"error": "INVALID_CLICK_ID", "created": "2026-11-21T11:00:00.000Z",
                     "url": "/acquisition?p1=" + C3 + "&security_token=SUPERSECRETTOKEN&txn_id=ORD-10", "campaign": "(ID: 23600) Acme App Install"}]
            return httpx.Response(200, json={"success": True, "data": rows if page == 1 else []})
        if path == "/v2/reports/postback":
            rows = [{"postback_id": "p1", "campaign": "(ID: 23600) Acme", "publisher": "(ID: 21) Alpha Ads", "conversion_id": "663df234427d5005192f60c2",
                     "status": 500, "attempts": 3, "full_url": "https://alpha.example/pb?click_id=x&token=PUBSECRET99", "resp_body": "Internal error",
                     "latency": "40 ms", "created": "2026-11-20T10:30:05.000Z"}]
            return httpx.Response(200, json={"success": True, "logs": rows if page == 1 else []})
        return httpx.Response(404, json={})


@pytest.fixture()
def imported(db):
    fake = FakeTrackier()
    client = TrackierClient(KEY, transport=httpx.MockTransport(fake), calls_per_window=1000)
    tenant = ensure_tenant(db, "demo.trackier.io", "admin@trackier-import.test", "Import-Pass-123")
    result = import_network(db, client, tenant.id, "demo.trackier.io", days=7, end=datetime(2026, 11, 25))
    return db, tenant, result, fake


def test_client_is_read_only_and_never_leaks_key(caplog):
    fake = FakeTrackier()
    c = TrackierClient(KEY, transport=httpx.MockTransport(fake))
    with pytest.raises(TrackierAPIError, match="not allowed"):
        c.get("/v2/editConv")
    with pytest.raises(TrackierAPIError, match="not allowed"):
        c.get("/v2/conversions/bulkUpload")
    assert not hasattr(c, "post") and not hasattr(c, "put") and not hasattr(c, "delete")
    assert KEY not in caplog.text


def test_ip_whitelist_hint_on_403():
    c = TrackierClient(KEY, transport=httpx.MockTransport(FakeTrackier(status=403)), max_retries=0)
    with pytest.raises(TrackierAPIError, match="whitelisted") as e:
        c.get("/v2/advertisers")
    assert e.value.status == 403 and KEY not in str(e.value)


def test_import_maps_documented_objects(imported):
    db, tenant, result, fake = imported
    c = result["counts"]
    assert (c["advertisers"], c["publishers"], c["campaigns"]) == (1, 2, 1)
    assert c["clicks"] == 3 and c["conversions"] == 2 and c["rejected_postbacks"] == 2 and c["publisher_postbacks"] == 1
    assert fake.calls.count("/v2/reports/clicks") == 2            # pageToken pagination followed
    assert fake.calls.count("/v2/publishers") == 3                # lastId pagination followed
    ds = get_data_source(db, tenant.id)
    assert ds.type == "trackier" and ds.network == "demo.trackier.io" and ds.label == "trackier:demo.trackier.io"


def test_imported_data_drives_investigations_honestly(imported):
    db, tenant, _, _ = imported
    repo = TrackingRepository(db, tenant.id)
    eng = AttributionEngine(repo, TenantThresholds())
    r = eng.investigate_click(C1)  # attributed, but publisher postback failed with HTTP 500
    checks = {x.key: x.status for x in r.checks}
    assert checks["click_exists"] == "pass" and checks["publisher_mapping"] == "unknown"   # assignments not available -> unknown, not fail
    assert any(i.code == "PUBLISHER_POSTBACK_FAILED" for i in r.issues)
    assert not any(i.code == "REVENUE_MISMATCH" for i in r.issues)                          # derived postbacks carry no amount
    # cancelled -> rejected; same txn on two clicks within advertiser scope -> duplicate
    assert any(i.code == "DUPLICATE_TRANSACTION" for i in eng.duplicate_scan().issues)
    # rejected postback whose click id lives in p1 -> missing click id, recoverable
    r3 = eng.investigate_click(C3)
    assert r3.issues[0].code == "MISSING_CLICK_ID" and "'p1'" in r3.issues[0].description
    # foreign click id never issued by this network -> unknown click id
    rej = {p.error_code for p in repo.postbacks(status="rejected")}
    assert rej == {"unknown_click_id", "missing_click_id"}


def test_secrets_from_trackier_logs_are_masked(imported):
    db, tenant, _, _ = imported
    repo = TrackingRepository(db, tenant.id)
    raw = " ".join(p.raw_query for p in repo.postbacks())
    urls = " ".join(p.url_masked for p in repo.publisher_postbacks())
    assert "SUPERSECRETTOKEN" not in raw and "PUBSECRET99" not in urls


def test_reimport_replaces_previous_import(imported):
    db, tenant, _, _ = imported
    client = TrackierClient(KEY, transport=httpx.MockTransport(FakeTrackier()), calls_per_window=1000)
    import_network(db, client, tenant.id, "demo.trackier.io", days=7, end=datetime(2026, 11, 25))
    assert len(TrackingRepository(db, tenant.id).clicks()) == 3


def test_trackier_tenant_api_labels_and_isolation(imported, client):
    db, tenant, _, _ = imported
    h = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": "admin@trackier-import.test", "password": "Import-Pass-123"}).json()["access_token"]}
    ds = client.get("/api/v1/data-source", headers=h).json()
    assert ds["type"] == "trackier" and "read-only" in ds["display"]
    ov = client.get("/api/v1/dashboard/overview", headers=h).json()
    assert ov["data_origin"] == "trackier:demo.trackier.io" and ov["kpis"]["clicks_analyzed"] == 3
    inv = client.post("/api/v1/attribution/investigate", headers=h, json={"click_id": C1}).json()
    assert inv["data_origin"] == "trackier:demo.trackier.io"
    st = client.get("/api/v1/integrations/trackier/status", headers=h).json()
    assert st["tenant_is_trackier"] and st["read_only"] and KEY not in str(st)
    # the synthetic tenant cannot see or trigger the Trackier tenant's data
    demo = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": "admin@demo.sentinel", "password": "Admin@123"}).json()["access_token"]}
    assert client.get(f"/api/v1/attribution/{C1}", headers=demo).json()["issue_category"] == "Data not found"
    assert client.post("/api/v1/integrations/trackier/sync", headers=demo).status_code == 409


def test_chat_understands_trackier_identifiers():
    e = extract_entities(f"investigate click {C1} for campaign 23600 and publisher #21")
    assert (e.click_id, e.campaign_id, e.publisher_id) == (C1, "23600", "21")
