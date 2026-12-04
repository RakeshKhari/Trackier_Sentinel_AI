"""Shared fixtures: isolated temporary SQLite DB seeded with the deterministic synthetic dataset."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="sentinel-test-"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP / 'test.db'}"
os.environ["AI_MODE"] = "demo"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["AUTO_SEED"] = "false"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["ENVIRONMENT"] = "test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.rate_limit import limiter  # noqa: E402
from app.core.tenant_settings import TenantThresholds  # noqa: E402
from app.database.seed import reset_and_seed  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.repositories.tracking import TrackingRepository  # noqa: E402
from app.services.claude_service import set_claude_service  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded_db():
    reset_and_seed(export=False)
    yield


@pytest.fixture(autouse=True)
def _reset_state():
    limiter.reset()
    set_claude_service(None)
    yield
    set_claude_service(None)


@pytest.fixture()
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture()
def repo(db):
    return TrackingRepository(db, 1)


@pytest.fixture()
def thresholds():
    return TenantThresholds()


@pytest.fixture(scope="session")
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def _login(client, email, password):
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def analyst(client):
    return _login(client, "analyst@demo.sentinel", "Analyst@123")


@pytest.fixture()
def admin(client):
    return _login(client, "admin@demo.sentinel", "Admin@123")


@pytest.fixture()
def viewer(client):
    return _login(client, "viewer@demo.sentinel", "Viewer@123")


@pytest.fixture()
def tenant_b(client):
    return _login(client, "admin@northwind.sentinel", "Northwind@123")
