"""Sentinel -> Snitch: findings become webhook events, sent once, never without a configured URL."""
from __future__ import annotations

import httpx
import pytest

from app.core.config import get_settings
from app.integrations import snitch


@pytest.fixture(autouse=True)
def default_severity(monkeypatch):
    """Tests use the default floor, whatever the local .env says."""
    monkeypatch.setattr(get_settings(), "snitch_min_severity", "high")


@pytest.fixture()
def snitch_url(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "snitch_webhook_url", "http://snitch.test/webhooks/generic")
    snitch._sent.clear()
    yield settings.snitch_webhook_url
    snitch._sent.clear()


@pytest.fixture()
def captured(monkeypatch):
    """Replaces the HTTP client so pushes are recorded instead of sent."""
    events: list[dict] = []
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        events.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "inc-test"})

    monkeypatch.setattr(snitch.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    return events


def test_findings_name_the_advertiser_as_client(db):
    events = snitch.findings_for_snitch(db, 1)
    cmp003 = next(e for e in events if e["details"]["campaign"] == "CMP003")
    assert cmp003["client"] == "ShopNest Retail"
    assert cmp003["feature"] == "campaign CMP003"
    assert cmp003["source"] == "trackier-sentinel"
    assert cmp003["details"]["severity"] in ("high", "critical")


def test_only_high_and_critical_by_default(db):
    assert all(e["details"]["severity"] in ("high", "critical") for e in snitch.findings_for_snitch(db, 1))


def test_nothing_is_sent_without_a_url(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "snitch_webhook_url", "")
    result = snitch.push_to_snitch(db, 1)
    assert result["sent"] == 0 and "not set" in result["note"]


def test_each_finding_is_sent_once(db, snitch_url, captured):
    first = snitch.push_to_snitch(db, 1)
    second = snitch.push_to_snitch(db, 1)
    assert first["sent"] == len(captured) > 0
    assert second["sent"] == 0 and second["skipped"] == first["sent"]


def test_push_endpoint_needs_analyst(client, viewer, analyst, snitch_url, captured):
    assert client.post("/api/v1/snitch/push", headers=viewer).status_code == 403
    response = client.post("/api/v1/snitch/push", headers=analyst)
    assert response.status_code == 200 and response.json()["sent"] > 0
