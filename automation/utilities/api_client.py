"""Thin API client that records request/response metadata for reports (never bodies with secrets)."""
from __future__ import annotations

import time

import httpx

from utilities.config import API_BASE_URL, QA_PASSWORD, QA_USER


class ApiClient:
    def __init__(self, base_url: str = API_BASE_URL):
        self.http = httpx.Client(base_url=f"{base_url}/api/v1", timeout=60)
        self.calls: list[dict] = []
        self.token: str | None = None

    def login(self, email: str = QA_USER, password: str = QA_PASSWORD) -> "ApiClient":
        r = self.request("POST", "/auth/login", json={"email": email, "password": password})
        r.raise_for_status()
        self.token = r.json()["access_token"]
        return self

    def request(self, method: str, path: str, **kw) -> httpx.Response:
        headers = kw.pop("headers", {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        started = time.monotonic()
        r = self.http.request(method, path, headers=headers, **kw)
        self.calls.append({"method": method, "path": path, "status": r.status_code, "ms": int((time.monotonic() - started) * 1000),
                           "request_id": r.headers.get("X-Request-ID")})
        return r

    def get(self, path: str, **kw) -> httpx.Response:
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw) -> httpx.Response:
        return self.request("POST", path, **kw)
