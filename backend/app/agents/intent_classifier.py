"""Agent 1 - Intent Classifier.

Entity IDs are always extracted deterministically (regex) - Claude only chooses intent/workflow, so it
cannot introduce identifiers the user never typed.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.prompts import INTENT_SYSTEM
from app.core.masking import escape_tags, mask_url, sanitize_text
from app.services.claude_service import ClaudeService, ClaudeUnavailable

log = logging.getLogger("sentinel.agent.intent")

Intent = Literal["ATTRIBUTION_INVESTIGATION", "POSTBACK_VALIDATION", "CAMPAIGN_HEALTH", "TRAFFIC_ANOMALY",
                 "CONVERSION_RECONCILIATION", "QA_FAILURE_ANALYSIS", "GENERAL_HELP"]
Workflow = Literal["click_lifecycle", "transaction_lookup", "missing_conversions", "duplicate_scan", "validate_url",
                   "failed_postbacks", "publisher_postbacks", "campaign_health", "declining_campaigns", "traffic_analysis",
                   "reconciliation", "qa_failures", "help"]


class ExtractedEntities(BaseModel):
    campaign_id: str | None = None
    publisher_id: str | None = None
    advertiser_id: str | None = None
    click_id: str | None = None
    transaction_id: str | None = None
    postback_url: str | None = None


class IntentResult(BaseModel):
    intent: Intent
    workflow: Workflow
    entities: ExtractedEntities = Field(default_factory=ExtractedEntities)
    confidence: Literal["low", "medium", "high"]
    rationale: str
    source: Literal["demo", "claude"] = "demo"
    alternatives: list[str] = Field(default_factory=list)
    clarification: str | None = None
    scores: dict[str, float] = Field(default_factory=dict)


class _ClaudeIntent(BaseModel):
    intent: Intent
    workflow: Workflow
    confidence: Literal["low", "medium", "high"]
    rationale: str


_RE = {
    "campaign_id": re.compile(r"\bCMP\d{3,}\b", re.I),
    "publisher_id": re.compile(r"\bPUB\d{3,}\b", re.I),
    "advertiser_id": re.compile(r"\bADV\d{3,}\b", re.I),
    "click_id": re.compile(r"\bCLK\d{3,}\b", re.I),
    "transaction_id": re.compile(r"\bTXN-[A-Z0-9\-]{3,}\b", re.I),
    "postback_url": re.compile(r"https?://\S+", re.I),
}

WORKFLOW_INTENT: dict[str, str] = {
    "click_lifecycle": "ATTRIBUTION_INVESTIGATION", "transaction_lookup": "ATTRIBUTION_INVESTIGATION",
    "missing_conversions": "ATTRIBUTION_INVESTIGATION", "duplicate_scan": "CONVERSION_RECONCILIATION",
    "validate_url": "POSTBACK_VALIDATION", "failed_postbacks": "POSTBACK_VALIDATION", "publisher_postbacks": "POSTBACK_VALIDATION",
    "campaign_health": "CAMPAIGN_HEALTH", "declining_campaigns": "CAMPAIGN_HEALTH", "traffic_analysis": "TRAFFIC_ANOMALY",
    "reconciliation": "CONVERSION_RECONCILIATION", "qa_failures": "QA_FAILURE_ANALYSIS", "help": "GENERAL_HELP",
}


# Real Trackier identifiers (github.com/trackier/api-docs): 24-hex click ids, numeric campaign/publisher/advertiser ids.
_TRACKIER_CLICK = re.compile(r"\b[0-9a-f]{24}\b", re.I)
_NUMERIC_ENTITY = {
    "campaign_id": re.compile(r"\b(?:campaign|camp|offer)(?:\s+id)?\s*[#:]?\s*(\d{2,})\b", re.I),
    "publisher_id": re.compile(r"\b(?:publisher|affiliate|pub)(?:\s+id)?\s*[#:]?\s*(\d{2,})\b", re.I),
    "advertiser_id": re.compile(r"\b(?:advertiser|adv)(?:\s+id)?\s*[#:]?\s*(\d{2,})\b", re.I),
}


def _canonical(k: str, v: str) -> str:
    v = v.strip()
    if k in ("postback_url", "transaction_id") or _TRACKIER_CLICK.fullmatch(v):
        return v  # hex click ids and transaction ids are case-sensitive
    return v.upper()


def extract_entities(text: str, overrides: dict | None = None) -> ExtractedEntities:
    found: dict[str, str | None] = {}
    text = text or ""
    url_free = _RE["postback_url"].sub(" ", text)  # never pick IDs out of a pasted URL's query string
    for k, rx in _RE.items():
        m = rx.search(text if k == "postback_url" else url_free)
        found[k] = _canonical(k, m.group(0)) if m else None
    if not found["click_id"]:
        m = _TRACKIER_CLICK.search(url_free)
        found["click_id"] = m.group(0) if m else None
    for k, rx in _NUMERIC_ENTITY.items():
        if not found[k]:
            m = rx.search(url_free)
            found[k] = m.group(1) if m else None
    for k, v in (overrides or {}).items():
        if v and k in found:
            found[k] = _canonical(k, v)
    return ExtractedEntities(**found)


# Weighted signals per workflow (deterministic). Several workflows can score; the best one wins and the
# runner-ups are reported as alternatives, so mixed questions are not decided by rule order alone.
SIGNALS: dict[str, list[tuple[str, float]]] = {
    "qa_failures": [(r"test (fail|run|result)|\bqa\b|regression|release|playwright|automation|flaky", 3)],
    "duplicate_scan": [(r"duplicat|same transaction|re-?used order|double.?count", 3)],
    "reconciliation": [(r"reconcil|compare .*(advertiser|platform|publisher)|advertiser (vs|and|versus) (platform|publisher)|discrepan|"
                        r"\bmismatch|do(es)? not match|don'?t match|counts? (differ|match)|(revenue|payout) (difference|mismatch)", 3)],
    "traffic_analysis": [(r"spike|traffic|\bips?\b|\bgeo|user.?agent|\bbots?\b|fraud|suspicious|click (flood|injection)", 3)],
    "missing_conversions": [(r"missing|not attributed|unattributed|\blost\b|losing|dropp?ed conversions|not (being )?(tracked|recorded|counted)|click.?id mapping|"
                             r"mapping issue|where are (my |the )?conversions|conversions? (are )?not", 3)],
    "declining_campaigns": [(r"declin|\bdrop|decreas|unusual|anomal|falling|went down|\bdip\b|clicks are increasing", 2)],
    "campaign_health": [(r"health|performance|\bcvr\b|conversion.?rate|\bkpi|\bepc\b|how is .* doing", 2)],
    "publisher_postbacks": [(r"publisher.*postback|postback.*publisher|not receiving|notification", 2)],
    "failed_postbacks": [(r"postback", 1), (r"postback.*(fail|error|reject|broken)|(fail|error|reject|broken).*postback", 1.5)],
    "validate_url": [(r"validat|check (the |this )?(postback )?url|macro", 1.5)],
}


def score_workflows(text: str, ent: ExtractedEntities) -> dict[str, float]:
    q = (text or "").lower()
    scores: dict[str, float] = {w: 0.0 for w in WORKFLOW_INTENT}
    for wf, rules in SIGNALS.items():
        for pattern, weight in rules:
            if re.search(pattern, q):
                scores[wf] += weight
    if ent.postback_url:
        scores["validate_url"] += 6
    if ent.click_id:
        scores["click_lifecycle"] += 4
    if ent.transaction_id:
        scores["transaction_lookup"] += 4
    if ent.publisher_id:
        scores["publisher_postbacks"] += 1.5 if "postback" in q else 0.5
    if ent.advertiser_id:
        scores["missing_conversions"] += 1
    if ent.campaign_id:
        scores["campaign_health"] += 1.5
        scores["missing_conversions"] += 0.5
        # "why did CMP001 drop" is a question about ONE campaign, not a portfolio scan
        scores["campaign_health"] += scores["declining_campaigns"]
        scores["declining_campaigns"] = 0
    elif scores["declining_campaigns"]:
        scores["declining_campaigns"] += 1
    scores["help"] = 0.5
    return scores


def classify_rules(text: str, ent: ExtractedEntities) -> IntentResult:
    scores = score_workflows(text, ent)
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], list(WORKFLOW_INTENT).index(kv[0])))
    (best, top), (_, second) = ranked[0], ranked[1]
    alternatives = [w for w, sc in ranked[1:4] if sc >= 1.5 and w != "help"]
    if top < 1.5:
        return IntentResult(intent="GENERAL_HELP", workflow="help", entities=ent, confidence="low", scores=scores,
                            rationale="No investigation intent recognised.",
                            clarification="Name an entity (e.g. CLK102, CMP001, PUB003, TXN-...) or a topic such as missing conversions, "
                                          "postback failures, campaign health, traffic quality or reconciliation.")
    conf = "high" if top >= 3 and top - second >= 1.5 else "medium" if top >= 2 else "low"
    why = f"Top signal '{best}' scored {top:g}" + (f"; alternatives considered: {', '.join(alternatives)}" if alternatives else "") + "."
    return IntentResult(intent=WORKFLOW_INTENT[best], workflow=best, entities=ent, confidence=conf, rationale=why,
                        alternatives=alternatives, scores=scores)


def mask_message(text: str) -> str:
    """Mask secrets inside any URL a user pasted (before persistence or LLM calls)."""
    return _RE["postback_url"].sub(lambda m: mask_url(m.group(0)), text or "")


class IntentClassifierAgent:
    def __init__(self, claude: ClaudeService):
        self.claude = claude

    def run(self, text: str, overrides: dict | None = None) -> tuple[IntentResult, str | None]:
        """Returns (intent, claude_error_note). Entities always come from deterministic extraction."""
        text = sanitize_text(text, 2000)
        ent = extract_entities(text, overrides)  # extracted from the raw text so validation sees the real URL
        rules = classify_rules(text, ent)
        if not self.claude.enabled:
            return rules, None
        hints = {k: v for k, v in sorted(rules.scores.items(), key=lambda kv: -kv[1]) if v > 0.5}
        safe_ent = ent.model_copy(update={"postback_url": mask_url(ent.postback_url) if ent.postback_url else None})
        try:
            res = self.claude.structured(system=INTENT_SYSTEM, purpose="intent", max_tokens=2000, schema=_ClaudeIntent,
                                         user=f"<user_query>{escape_tags(mask_message(text))}</user_query>\n"
                                              f"<extracted_entities>{safe_ent.model_dump_json(exclude_none=True)}</extracted_entities>\n"
                                              f"<keyword_scores>{json.dumps(hints)}</keyword_scores>")
            out: _ClaudeIntent = res.output  # type: ignore[assignment]
        except ClaudeUnavailable as exc:
            log.warning("intent classification fell back to rules: %s", exc)
            return rules, str(exc)
        workflow = out.workflow
        # Deterministic guards: entity-specific workflows require the entity to be present.
        if (workflow == "click_lifecycle" and not ent.click_id) or (workflow == "transaction_lookup" and not ent.transaction_id) \
                or (workflow == "validate_url" and not ent.postback_url):
            workflow = rules.workflow
        # A hesitant LLM answer never overrides a clear deterministic match.
        if out.confidence == "low" and rules.confidence == "high" and workflow != rules.workflow:
            workflow = rules.workflow
        alts = [w for w in ([rules.workflow] + rules.alternatives) if w != workflow][:3]
        return IntentResult(intent=WORKFLOW_INTENT[workflow], workflow=workflow, entities=ent, confidence=out.confidence,
                            rationale=sanitize_text(out.rationale, 400) + ("" if workflow == out.workflow else " (overridden by deterministic guard)"),
                            source="claude", alternatives=alts, scores=rules.scores), None
