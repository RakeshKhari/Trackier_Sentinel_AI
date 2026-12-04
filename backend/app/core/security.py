"""Authentication (signed bearer tokens), password hashing and role-based authorization."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.entities import User

ROLE_RANK = {"viewer": 1, "analyst": 2, "admin": 3}
PBKDF2_ITERATIONS = 120_000


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest.hex()}"


# Pre-computed so unknown e-mails cost the same PBKDF2 time as wrong passwords (no user enumeration by timing)
DUMMY_HASH = hash_password("timing-equaliser", salt="0" * 32)


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
    return hmac.compare_digest(calc.hex(), digest)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def create_token(user: User) -> tuple[str, int]:
    settings = get_settings()
    exp = int(time.time()) + settings.token_ttl_minutes * 60
    payload = _b64(json.dumps({"sub": user.id, "tid": user.tenant_id, "role": user.role, "exp": exp}).encode())
    sig = _b64(hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}", exp


def decode_token(token: str) -> dict:
    settings = get_settings()
    try:
        payload, sig = token.split(".")
    except ValueError as exc:
        raise ValueError("malformed token") from exc
    if not (payload.isascii() and sig.isascii()):
        raise ValueError("malformed token")
    expected = _b64(hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected.encode(), sig.encode()):
        raise ValueError("bad signature")
    data = json.loads(_unb64(payload))
    if data.get("exp", 0) < time.time():
        raise ValueError("expired")
    return data


@dataclass(frozen=True)
class Principal:
    user_id: int
    tenant_id: int
    role: str
    email: str
    full_name: str

    def has_role(self, minimum: str) -> bool:
        return ROLE_RANK.get(self.role, 0) >= ROLE_RANK[minimum]


_UNAUTH = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Authentication required",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        raise _UNAUTH
    try:
        claims = decode_token(header[7:].strip())
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        raise _UNAUTH from None
    user = db.get(User, claims.get("sub"))
    if user is None or not user.is_active or user.tenant_id != claims.get("tid"):
        raise _UNAUTH
    principal = Principal(user.id, user.tenant_id, user.role, user.email, user.full_name)
    request.state.principal = principal
    return principal


def require_role(minimum: str):
    def _dep(principal: Principal = Depends(get_current_principal)) -> Principal:
        if not principal.has_role(minimum):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Requires role '{minimum}' or higher")
        return principal

    return _dep


require_viewer = require_role("viewer")
require_analyst = require_role("analyst")
require_admin = require_role("admin")
