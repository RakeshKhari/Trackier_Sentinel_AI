"""READ-ONLY client for the Trackier Admin API (v2).

Contract source (verified, not assumed): Trackier's official OpenAPI spec
https://github.com/trackier/api-docs (admin-openapi-1.2.59.yaml, "Trackier Admin API Docs", v2) and
help.trackier.com articles 8693804 / 6984075.

* Base URL https://api.trackier.com, header `x-api-key`. The network is identified by the key.
* Calls must come from an IP whitelisted in the panel (Automation -> API).
* Documented rate limit: 50 calls / 10 s per network -> we self-throttle to 40 / 10 s.

Safety: Trackier does not document a read-only key, so read-only is enforced HERE. This class exposes only GET,
and only for an allow-list of reporting/listing paths. Write endpoints (editConv, bulkUpload, ...) are unreachable.
The key is never logged or returned.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Iterator

import httpx

log = logging.getLogger("sentinel.trackier")

ALLOWED_GET_PATHS = (
    re.compile(r"^/v2/advertisers$"),
    re.compile(r"^/v2/publishers$"),
    re.compile(r"^/v2/campaigns$"),
    re.compile(r"^/v2/network/conversions$"),
    re.compile(r"^/v2/reports/clicks$"),
    re.compile(r"^/v2/network/postbacklogs$"),
    re.compile(r"^/v2/reports/postback$"),
    re.compile(r"^/v2/reports/custom$"),
)


class TrackierAPIError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class TrackierClient:
    def __init__(self, api_key: str, base_url: str = "https://api.trackier.com", timeout: float = 60.0,
                 calls_per_window: int = 40, window_seconds: float = 10.0, max_retries: int = 3,
                 transport: httpx.BaseTransport | None = None):
        if not api_key:
            raise TrackierAPIError("TRACKIER_API_KEY is not configured")
        self._http = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                  headers={"x-api-key": api_key, "Accept": "application/json", "User-Agent": "trackier-sentinel-ai/1.0 (read-only)"})
        self._calls: deque[float] = deque()
        self._limit, self._window = calls_per_window, window_seconds
        self._lock = threading.Lock()
        self.max_retries = max_retries
        self.requests_made = 0

    # ------------------------------------------------------------------ core
    def _throttle(self) -> None:
        with self._lock:
            now = time.monotonic()
            while self._calls and now - self._calls[0] > self._window:
                self._calls.popleft()
            if len(self._calls) >= self._limit:
                time.sleep(max(0.0, self._window - (now - self._calls[0])) + 0.05)
            self._calls.append(time.monotonic())

    def get(self, path: str, params: list[tuple[str, str]] | dict | None = None) -> dict:
        if not any(rx.match(path) for rx in ALLOWED_GET_PATHS):
            raise TrackierAPIError(f"Path not allowed by the read-only client: {path}")
        delay = 1.0
        for attempt in range(self.max_retries + 1):
            self._throttle()
            self.requests_made += 1
            try:
                r = self._http.get(path, params=params)
            except httpx.HTTPError as exc:
                if attempt == self.max_retries:
                    raise TrackierAPIError(f"Network error calling Trackier ({type(exc).__name__})") from None
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError:
                    raise TrackierAPIError("Trackier returned a non-JSON response", 200) from None
            if r.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                time.sleep(float(r.headers.get("Retry-After", delay)))
                delay *= 2
                continue
            hint = {401: "API key invalid/regenerated, or wrong data center",
                    403: "key lacks permission, or this machine's IP is not whitelisted (Automation -> API)",
                    404: "endpoint not found"}.get(r.status_code, "request failed")
            raise TrackierAPIError(f"Trackier API {path} returned HTTP {r.status_code}: {hint}", r.status_code)
        raise TrackierAPIError("Trackier API retries exhausted")

    # ------------------------------------------------------------------ paginators (one per documented style)
    def iter_last_id(self, path: str, key: str, limit: int | None = None, max_pages: int = 200) -> Iterator[dict]:
        """`lastId` cursor (campaigns, advertisers, publishers)."""
        last_id: str | None = None
        for _ in range(max_pages):
            params: dict = {}
            if last_id:
                params["lastId"] = last_id
            if limit:
                params["limit"] = limit
            data = self.get(path, params)
            rows = data.get(key) or []
            yield from rows
            nxt = data.get("lastId") or (rows[-1].get("id") if rows else None)
            if not rows or not nxt or str(nxt) == str(last_id):
                return
            last_id = str(nxt)

    def iter_pages(self, path: str, key: str, params: list[tuple[str, str]], limit: int, max_rows: int) -> Iterator[dict]:
        """`page` + `limit` (conversions, postback logs, postback sent logs)."""
        seen = 0
        for page in range(1, 10_000):
            data = self.get(path, params + [("page", str(page)), ("limit", str(limit))])
            rows = data.get(key) or []
            for row in rows:
                yield row
                seen += 1
                if seen >= max_rows:
                    return
            if len(rows) < limit:
                return

    def iter_page_token(self, path: str, key: str, params: list[tuple[str, str]], limit: int, max_rows: int) -> Iterator[dict]:
        """`pageToken` / `nextPageToken` + `hasNextPage` (clicks report)."""
        token: str | None = None
        seen = 0
        while True:
            data = self.get(path, params + [("limit", str(limit))] + ([("pageToken", token)] if token else []))
            for row in data.get(key) or []:
                yield row
                seen += 1
                if seen >= max_rows:
                    return
            token = data.get("nextPageToken")
            if not data.get("hasNextPage") or not token:
                return

    def close(self) -> None:
        self._http.close()
