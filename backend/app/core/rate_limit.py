"""Simple in-process sliding-window rate limiter (swap for Redis in multi-instance deployments)."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.core.config import get_settings


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_seconds:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def _client_key(request: Request) -> str:
    """Key by VERIFIED user when a valid token is present (route dependencies run before auth, so verify here);
    unauthenticated traffic uses a separate per-IP bucket and can never exhaust a user's budget."""
    from app.core.security import decode_token

    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        try:
            return f"user:{decode_token(header[7:].strip())['sub']}"
        except Exception:  # noqa: BLE001 - invalid tokens are treated as anonymous
            pass
    return f"anon:{request.client.host if request.client else 'unknown'}"


def rate_limit(bucket: str):
    """FastAPI dependency factory. bucket in {'default','ai','login'}."""

    def _dep(request: Request) -> None:
        s = get_settings()
        limit = {
            "ai": s.rate_limit_ai_per_minute,
            "login": s.rate_limit_login_per_minute,
        }.get(bucket, s.rate_limit_default_per_minute)
        if not limiter.check(f"{bucket}:{_client_key(request)}", limit):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please retry shortly.",
                headers={"Retry-After": "60"},
            )

    return _dep
