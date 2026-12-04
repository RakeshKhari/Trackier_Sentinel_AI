"""API request/response schemas (validated at the edge)."""
from __future__ import annotations

from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field, field_validator

T = TypeVar("T")

ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_\-]{1,63}$"


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    tenant_id: int
    tenant_name: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: int
    user: UserOut


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    campaign_id: str | None = Field(default=None, pattern=ID_PATTERN)
    publisher_id: str | None = Field(default=None, pattern=ID_PATTERN)
    click_id: str | None = Field(default=None, pattern=ID_PATTERN)
    conversation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class AttributionRequest(BaseModel):
    click_id: str | None = Field(default=None, pattern=ID_PATTERN)
    transaction_id: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9_\-.:]{1,128}$")
    campaign_id: str | None = Field(default=None, pattern=ID_PATTERN)
    publisher_id: str | None = Field(default=None, pattern=ID_PATTERN)


class PostbackValidateRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4096)
    profile_id: int | None = Field(default=None, ge=1)
    advertiser_id: str | None = Field(default=None, pattern=ID_PATTERN)
    explain: bool = True


class MacroField(BaseModel):
    param: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    macro: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_\-\.]*$")
    required: bool = False
    kind: Literal["macro", "secret", "literal"] = "macro"


class ProfileIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    integration_type: Literal["advertiser", "publisher"]
    description: str = Field(default="", max_length=1000)
    macro_open: str = Field(default="{", min_length=1, max_length=4)
    macro_close: str = Field(default="}", min_length=1, max_length=4)
    require_https: bool = True
    fields: dict[str, MacroField]

    @field_validator("fields")
    @classmethod
    def _fields_keys(cls, v: dict) -> dict:
        if not v:
            raise ValueError("at least one field mapping is required")
        for k in v:
            if not k.replace("_", "").isalnum() or len(k) > 40:
                raise ValueError(f"invalid canonical field name: {k[:40]}")
        return v


class ProfileOut(ProfileIn):
    id: int
    is_example: bool
    updated_at: datetime | None = None


class TrafficRequest(BaseModel):
    campaign_id: str | None = Field(default=None, pattern=ID_PATTERN)
    publisher_id: str | None = Field(default=None, pattern=ID_PATTERN)
    start: datetime | None = None
    end: datetime | None = None


class QARunRequest(BaseModel):
    suite: Literal["api_workflows", "ui_journeys", "trackier_workflows_staging", "failure_triage_demo"]
