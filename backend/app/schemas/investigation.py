"""Structured investigation output shared by all engines/agents (Pydantic, validated end-to-end)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "low", "medium", "high", "critical"]
Confidence = Literal["low", "medium", "high"]
CheckStatus = Literal["pass", "fail", "warn", "skip", "unknown"]
FindingKind = Literal["fact", "hypothesis"]

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


class Entities(BaseModel):
    campaign_id: str | None = None
    campaign_name: str | None = None
    advertiser_id: str | None = None
    advertiser_name: str | None = None
    publisher_id: str | None = None
    publisher_name: str | None = None
    click_id: str | None = None
    transaction_id: str | None = None


class Evidence(BaseModel):
    source: str  # e.g. "clicks", "advertiser_postbacks"
    reference: str  # record identifier
    label: str
    kind: FindingKind = "fact"
    observed_at: datetime | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class LifecycleCheck(BaseModel):
    step: int
    key: str
    title: str
    status: CheckStatus
    detail: str
    timestamp: datetime | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class Issue(BaseModel):
    code: str
    category: str
    title: str
    description: str
    severity: Severity
    kind: FindingKind = "fact"
    evidence_refs: list[str] = Field(default_factory=list)


class Correlation(BaseModel):
    """A deterministic cross-record finding (computed in Python, never by the LLM)."""

    id: str  # e.g. corr:changepoint:ADV001
    title: str
    statement: str
    strength: Literal["strong", "moderate", "weak"]
    supports: list[str] = Field(default_factory=list)  # issue codes this corroborates
    contradicts: list[str] = Field(default_factory=list)  # issue codes / hypotheses this weakens
    data: dict[str, Any] = Field(default_factory=dict)


class ProbableCause(BaseModel):
    cause: str
    confidence: Confidence
    supporting_evidence: list[str] = Field(default_factory=list)
    rationale: str = ""  # why this confidence level
    contradicting_evidence: list[str] = Field(default_factory=list)
    how_to_confirm: str = ""
    confidence_capped: bool = False  # lowered by the deterministic evidence-strength ceiling


class NextStep(BaseModel):
    action: str
    purpose: str = ""  # what it would confirm or rule out
    priority: Literal["high", "medium", "low"] = "medium"


class RootCauseAnalysis(BaseModel):
    summary: str
    confirmed_facts: list[str]
    probable_causes: list[ProbableCause]
    alternative_explanations: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    recommended_actions: list[str]
    confidence: Confidence
    assumptions: list[str] = Field(default_factory=list)
    next_steps: list[NextStep] = Field(default_factory=list)
    correlations_used: list[str] = Field(default_factory=list)
    confidence_rationale: str = ""
    evidence_strength: int | None = None  # deterministic score behind the confidence ceiling


class AIAttribution(BaseModel):
    source: Literal["demo", "claude", "claude_error_fallback_demo"]
    model: str | None = None
    note: str
    usage: dict[str, int] | None = None


class InvestigationResult(BaseModel):
    id: str | None = None
    conversation_id: str | None = None
    intent: str
    workflow: str
    title: str
    summary: str
    entities: Entities = Field(default_factory=Entities)
    severity: Severity
    confidence: Confidence
    issue_category: str | None = None
    issues: list[Issue] = Field(default_factory=list)
    checks: list[LifecycleCheck] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    correlations: list[Correlation] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    tables: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    root_cause: RootCauseAnalysis | None = None
    recommended_actions: list[str] = Field(default_factory=list)
    timestamps: dict[str, datetime | None] = Field(default_factory=dict)
    ai: AIAttribution | None = None
    data_origin: str = "synthetic"
    created_at: datetime | None = None


def max_severity(issues: list[Issue], default: Severity = "info") -> Severity:
    if not issues:
        return default
    return max((i.severity for i in issues), key=lambda s: SEVERITY_RANK[s])
