"""Application configuration loaded from environment variables (.env supported)."""
from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Trackier Sentinel AI"
    environment: Literal["development", "test", "production"] = "development"

    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'sentinel.db'}"
    auto_seed: bool = True

    # Auth
    secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    token_ttl_minutes: int = 12 * 60

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Rate limiting (requests per minute)
    rate_limit_default_per_minute: int = 240
    rate_limit_ai_per_minute: int = 30
    rate_limit_login_per_minute: int = 10

    # Uploads
    max_upload_bytes: int = 2 * 1024 * 1024
    max_csv_rows: int = 50_000

    # AI / Claude
    ai_mode: Literal["auto", "demo", "claude"] = "auto"
    anthropic_api_key: str | None = None
    claude_model: str = "claude-opus-5-5"
    claude_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    claude_timeout_seconds: float = 60.0
    claude_max_retries: int = 2
    claude_max_tokens: int = 8000
    claude_enable_server_fallback: bool = True

    # QA Release Guardian
    qa_base_url: str = "http://127.0.0.1:5173"
    qa_api_base_url: str = "http://127.0.0.1:8000"
    qa_staging_base_url: str | None = None  # only set for an explicitly authorized staging env
    qa_run_timeout_seconds: int = 600

    # Trackier read-only import (real network data). The key never leaves the backend.
    trackier_api_key: str | None = None
    trackier_api_base: str = "https://api.trackier.com"
    trackier_network: str = "demo.trackier.io"
    trackier_sync_days: int = 7
    trackier_timezone: str = "UTC"
    trackier_max_clicks: int = 100_000
    trackier_max_conversions: int = 50_000

    # Snitch (the voice agent that phones the account owner). Empty URL = never sends anything.
    snitch_webhook_url: str = ""  # e.g. http://127.0.0.1:4600/webhooks/generic
    snitch_auto_push: bool = False  # True = push new findings on a timer; False = only via POST /snitch/push
    snitch_push_every_seconds: int = 300
    snitch_min_severity: Literal["medium", "high", "critical"] = "high"

    @field_validator("secret_key", mode="before")
    @classmethod
    def _secret_not_empty(cls, v):
        # An empty SECRET_KEY (e.g. copied .env.example) must never become an empty HMAC key.
        if not v or len(str(v)) < 16:
            import logging

            logging.getLogger("sentinel.config").warning("SECRET_KEY missing/too short - using a random per-process key (sessions reset on restart)")
            return secrets.token_urlsafe(48)
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def claude_available(self) -> bool:
        return bool(self.anthropic_api_key) and self.ai_mode in ("auto", "claude")

    @property
    def effective_ai_mode(self) -> str:
        if self.ai_mode == "demo":
            return "demo"
        return "claude" if self.anthropic_api_key else "demo"


@lru_cache
def get_settings() -> Settings:
    return Settings()
