"""Secret masking + untrusted-input sanitization helpers."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SECRET_PARAM_NAMES = {
    "token", "security_token", "secret", "api_key", "apikey", "key", "auth", "password", "pass", "pwd", "passwd",
    "signature", "sig", "sign", "hash", "access_token", "secure", "security", "client_secret", "auth_token", "bearer",
    "private_key", "session", "sessionid", "credentials",
}
_MACRO_RE = re.compile(r"^(\{[^{}]*\}|\[[^\[\]]*\]|\$\{[^{}]*\}|#[^#]*#|%[A-Za-z_]+%)$")


def is_secret_param(name: str) -> bool:
    n = name.lower().strip().replace("-", "_")
    return n in SECRET_PARAM_NAMES or n.endswith(("_token", "_secret", "_key", "_password", "_sig", "_signature"))


def looks_like_macro(value: str) -> bool:
    return bool(_MACRO_RE.match(value or ""))


def mask_value(value: str) -> str:
    if not value:
        return value
    if looks_like_macro(value):
        return value  # macros are placeholders, not secrets
    if len(value) <= 4:
        return "****"
    return f"{value[:2]}****{value[-2:]}"


def mask_secret(value: str) -> str:
    """Mask a value known to be a secret, even when it looks like a macro (audit #8)."""
    if not value:
        return value
    return "****" if len(value) <= 4 else f"{value[:2]}****{value[-2:]}"


def mask_query_string(query: str) -> str:
    pairs = parse_qsl(query, keep_blank_values=True)
    return urlencode([(k, mask_secret(v) if is_secret_param(k) else v) for k, v in pairs], safe="{}[]$*")


def safe_netloc(parts) -> str:
    """Rebuild the authority without user:password credentials (audit #6)."""
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    return f"{host}:{port}" if port else host


def mask_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        netloc = safe_netloc(parts)
    except ValueError:
        return "[unparseable URL]"
    fragment = mask_query_string(parts.fragment) if "=" in parts.fragment else ("****" if parts.fragment else "")
    return urlunsplit(parts._replace(netloc=netloc, query=mask_query_string(parts.query), fragment=fragment))


def escape_tags(text: str) -> str:
    """Neutralise angle brackets so untrusted data cannot close the <evidence>/<user_query> wrapper (prompt injection)."""
    return (text or "").replace("<", "\\u003c").replace(">", "\\u003e")


_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(value: str, max_len: int = 2000) -> str:
    """Strip control characters and bound length for untrusted strings."""
    return _CTRL_RE.sub("", value or "")[:max_len]


def csv_safe(value: object) -> object:
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value
