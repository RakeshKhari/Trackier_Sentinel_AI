"""Agent 6 - Root Cause Analysis Agent.

Reasoning contract (both Claude and demo mode):
* Confirmed facts ALWAYS come from the deterministic engine (checks, issues, correlations) - never from the LLM.
* Several competing hypotheses are weighed against deterministic correlations; each carries a rationale,
  supporting AND contradicting evidence references, and a concrete test that would confirm or refute it.
* Confidence is justified and bounded: a deterministic evidence-strength score sets a ceiling that no
  hypothesis may exceed (Claude's self-reported confidence is capped, and the cap is disclosed).
* Claude output is rejected and retried when it (a) references identifiers absent from the evidence,
  (b) cites evidence references that do not exist, or (c) merely restates the deterministic summary.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.prompts import ROOT_CAUSE_SYSTEM
from app.core.masking import escape_tags
from app.schemas.investigation import (
    AIAttribution,
    InvestigationResult,
    NextStep,
    ProbableCause,
    RootCauseAnalysis,
)
from app.services.attribution import primary_issue
from app.services.claude_service import ClaudeService, ClaudeUnavailable
from app.services.correlation import confidence_ceiling, evidence_strength
from app.services.playbook import EVIDENCE_RULES, MAX_CONFIDENCE, playbook

log = logging.getLogger("sentinel.agent.rootcause")

ID_RE = re.compile(r"\b(?:CLK\d{3,}|CMP\d{3,}|PUB\d{3,}|ADV\d{3,}|APB-\d{6}|CNV-\d{6}|TXN-[A-Z0-9][A-Z0-9\-]+[A-Z0-9]|[0-9a-f]{24})\b")
_RANK = {"low": 0, "medium": 1, "high": 2}
_LEVEL = ["low", "medium", "high"]
RESTATEMENT_THRESHOLD = 0.85


def _cap(conf: str, ceiling: str) -> tuple[str, bool]:
    return (ceiling, True) if _RANK[conf] > _RANK[ceiling] else (conf, False)


# ---------------------------------------------------------------------- Claude output schema
class _ClaudeHypothesis(BaseModel):
    cause: str = Field(max_length=600)
    confidence: Literal["low", "medium", "high"]
    rationale: str = Field(max_length=800, description="Why this confidence: which evidence supports it and what weakens it")
    supporting_evidence: list[str] = Field(default_factory=list, max_length=8, description="Evidence references copied exactly from allowed_references")
    contradicting_evidence: list[str] = Field(default_factory=list, max_length=8)
    how_to_confirm: str = Field(max_length=400, description="A concrete check that would confirm or refute this hypothesis")


class _ClaudeNextStep(BaseModel):
    action: str = Field(max_length=400)
    purpose: str = Field(max_length=300, description="Which hypothesis it confirms or rules out")
    priority: Literal["high", "medium", "low"]


class _ClaudeRCA(BaseModel):
    summary: str = Field(max_length=1200, description="The interpretation - not a restatement of the deterministic summary")
    hypotheses: list[_ClaudeHypothesis] = Field(min_length=1, max_length=5)
    assumptions: list[str] = Field(default_factory=list, max_length=6, description="Things assumed true that the evidence does not prove")
    alternative_explanations: list[str] = Field(default_factory=list, max_length=6)
    missing_evidence: list[str] = Field(default_factory=list, max_length=6)
    next_steps: list[_ClaudeNextStep] = Field(min_length=1, max_length=6)
    correlations_used: list[str] = Field(default_factory=list, max_length=10)
    confidence: Literal["low", "medium", "high"]
    confidence_rationale: str = Field(max_length=600)


# ---------------------------------------------------------------------- deterministic helpers
def confirmed_facts(r: InvestigationResult) -> list[str]:
    facts: list[str] = []
    for c in r.checks:
        if c.status in ("fail", "warn"):
            facts.append(f"[{c.title}] {c.detail}")
    for i in r.issues:
        if i.kind == "fact" and i.description not in " ".join(facts):
            facts.append(i.description)
    for c in r.correlations:
        if c.strength in ("strong", "moderate"):
            facts.append(f"[Correlation: {c.title}] {c.statement}")
    if not facts:
        facts.append(r.summary)
    return facts[:14]


def allowed_references(r: InvestigationResult) -> set[str]:
    refs = {e.reference for e in r.evidence} | {c.id for c in r.correlations} | {i.code for i in r.issues}
    refs |= {f"check:{c.key}" for c in r.checks}
    for i in r.issues:
        refs |= set(i.evidence_refs)
    return refs


def issue_ceiling(r: InvestigationResult, code: str) -> tuple[str, float]:
    score = evidence_strength(r, code)
    ceiling = confidence_ceiling(score)
    limit = MAX_CONFIDENCE.get(code)
    if limit and _RANK[ceiling] > _RANK[limit]:
        ceiling = limit
    return ceiling, score


def _rule_matches(op: str, actual, expected) -> bool:
    if op == "eq":
        return actual == expected
    if op == "gt":
        return isinstance(actual, (int, float)) and actual > expected
    if op == "nonempty":
        return bool(actual)
    return False


def _evaluate_hypotheses(code: str, r: InvestigationResult, ceiling: str, primary: bool) -> list[ProbableCause]:
    """Score the playbook's competing hypotheses for one issue against the deterministic correlations."""
    pb = playbook(code)
    issue = next((i for i in r.issues if i.code == code), None)
    if not pb["causes"]:
        # No catalogued hypotheses: the finding itself is the only evidence-backed explanation - never invent one.
        if issue is None:
            return []
        conf, capped = _cap("medium" if issue.kind == "fact" and issue.evidence_refs else "low", ceiling)
        return [ProbableCause(cause=f"{issue.title}: {issue.description}", confidence=conf, supporting_evidence=issue.evidence_refs[:4] or [issue.code],
                              rationale="Directly reported by the deterministic engine; no competing hypotheses are catalogued for this finding.",
                              how_to_confirm="Re-check the underlying records referenced in the evidence.", confidence_capped=capped)]
    corr_by_prefix = r.correlations
    scored = []
    for idx, (cause, base) in enumerate(pb["causes"]):
        score = _RANK[base]
        support, contra, reasons = [], [], []
        for (ci, prefix, key, op, value, delta, reason) in EVIDENCE_RULES.get(code, []):
            if ci != idx:
                continue
            for c in corr_by_prefix:
                if c.id.startswith(prefix) and key in c.data and _rule_matches(op, c.data[key], value):
                    score += delta
                    (support if delta > 0 else contra).append(c.id)
                    reasons.append(("+" if delta > 0 else "-") + f" {reason} ({c.title.lower()})")
        issue = next((i for i in r.issues if i.code == code), None)
        if idx == 0 and issue:
            support = list(dict.fromkeys(issue.evidence_refs[:3] + support))
        level = _LEVEL[max(0, min(2, score))]
        if not primary:
            level = min(level, "medium", key=lambda x: _RANK[x])
        level, capped = _cap(level, ceiling)
        rationale = ("Evidence: " + "; ".join(reasons) + "." if reasons else
                     "No deterministic correlation discriminates this hypothesis; confidence reflects the typical prior for this issue type.")
        if capped:
            rationale += f" Capped at '{ceiling}' by the deterministic evidence-strength ceiling."
        scored.append((score, idx, ProbableCause(cause=cause, confidence=level, supporting_evidence=support, contradicting_evidence=contra,
                                                 rationale=rationale, how_to_confirm=(pb["missing"][min(idx, len(pb["missing"]) - 1)] if pb["missing"] else ""),
                                                 confidence_capped=capped)))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [pc for _, _, pc in scored]


def demo_root_cause(r: InvestigationResult) -> RootCauseAnalysis:
    facts = confirmed_facts(r)
    prim = primary_issue(r.issues)
    if not prim:
        return RootCauseAnalysis(summary=f"No issues detected. {r.summary}", confirmed_facts=facts, probable_causes=[],
                                 recommended_actions=["No action required. Continue routine monitoring."], confidence="high",
                                 confidence_rationale="All deterministic checks passed; there is nothing to explain.")
    ceiling, strength = issue_ceiling(r, prim.code)
    ordered = [prim] + [i for i in r.issues if i is not prim]
    causes: list[ProbableCause] = []
    alts, missing, actions, steps = [], [], [], []
    for idx, issue in enumerate(ordered[:3]):
        c_ceiling = ceiling if idx == 0 else issue_ceiling(r, issue.code)[0]
        hyps = _evaluate_hypotheses(issue.code, r, c_ceiling, primary=idx == 0)
        causes += hyps[: (3 if idx == 0 else 1)]
        pb = playbook(issue.code)
        alts += [a for a in pb["alternatives"] if a not in alts]
        missing += [m for m in pb["missing"] if m not in missing]
        actions += [a for a in pb["actions"] if a not in actions]
        for h in hyps[: (2 if idx == 0 else 1)]:
            if h.how_to_confirm:
                steps.append(NextStep(action=f"Obtain: {h.how_to_confirm}", purpose=f"Confirms or refutes: {h.cause}",
                                      priority="high" if idx == 0 else "medium"))
    if not causes:
        return RootCauseAnalysis(summary=f"{prim.title}. {prim.description}", confirmed_facts=facts, probable_causes=[], alternative_explanations=alts[:5],
                                 missing_evidence=missing[:5], recommended_actions=actions[:7] or ["Review the findings listed above."], confidence="low",
                                 confidence_rationale="No hypothesis could be formed from the available evidence.")
    top = causes[0]
    used = sorted({ref for c in causes for ref in c.supporting_evidence + c.contradicting_evidence if ref.startswith("corr:")})
    runner = causes[1] if len(causes) > 1 and causes[1].cause != top.cause else None
    summary = (f"{prim.title}. Leading hypothesis ({top.confidence} confidence): {top.cause} "
               + (f"It is preferred over '{runner.cause}' because: {top.rationale}" if runner else top.rationale))
    assumptions = ["The tracking records in the analysed window are complete (no ingestion gaps).",
                   "Timestamps from advertisers are UTC unless stated otherwise."]
    return RootCauseAnalysis(
        summary=summary[:1200], confirmed_facts=facts, probable_causes=causes[:5], alternative_explanations=alts[:5], missing_evidence=missing[:5],
        recommended_actions=actions[:7], confidence=top.confidence, assumptions=assumptions, next_steps=steps[:5], correlations_used=used,
        confidence_rationale=(f"Deterministic evidence strength for {prim.code} is {strength:g} "
                              f"(direct observation + {sum(1 for c in r.correlations if prim.code in c.supports)} corroborating and "
                              f"{sum(1 for c in r.correlations if prim.code in c.contradicts)} contradicting correlations), which allows at most '{ceiling}' confidence"
                              + (f"; {prim.code} root causes cannot be observed directly from platform data, so confidence is limited to '{MAX_CONFIDENCE[prim.code]}' until advertiser-side evidence is obtained."
                                 if prim.code in MAX_CONFIDENCE else ".")),
        evidence_strength=int(round(strength)),
    )


# ---------------------------------------------------------------------- payload for Claude
def _evidence_payload(r: InvestigationResult) -> dict:
    def trim(v, n=300):
        if isinstance(v, str):
            return escape_tags(v[:n])
        if isinstance(v, dict):
            return {k: trim(x, n) for k, x in list(v.items())[:25]}
        if isinstance(v, list):
            return [trim(x, n) for x in v[:12]]
        return v
    strengths = {i.code: {"evidence_strength": issue_ceiling(r, i.code)[1], "confidence_ceiling": issue_ceiling(r, i.code)[0]} for i in r.issues[:8]}
    return {
        "title": r.title, "workflow": r.workflow, "deterministic_summary": trim(r.summary, 800),
        "entities": r.entities.model_dump(exclude_none=True),
        "issues": [trim(i.model_dump()) for i in r.issues[:12]],
        "lifecycle_checks": [trim(c.model_dump(mode="json")) for c in r.checks],
        "correlations": [trim(c.model_dump(mode="json"), 600) for c in r.correlations[:12]],
        "evidence_strength_by_issue": strengths,
        "evidence": [trim(e.model_dump(mode="json")) for e in r.evidence[:20]],
        "metrics": trim(r.metrics), "tables": {k: trim(v) for k, v in list(r.tables.items())[:4]},
        "timestamps": {k: (v.isoformat() if v else None) for k, v in r.timestamps.items()},
        "reference_playbook": {i.code: {"competing_hypotheses": [c for c, _ in playbook(i.code)["causes"]],
                                        "typical_checks": playbook(i.code)["actions"][:3]} for i in r.issues[:5]},
        "allowed_references": sorted(allowed_references(r))[:200],
    }


class RootCauseAgent:
    def __init__(self, claude: ClaudeService):
        self.claude = claude

    def run(self, r: InvestigationResult, claude_note: str | None = None) -> tuple[RootCauseAnalysis, AIAttribution]:
        demo_note = "Deterministic demo mode: hypotheses ranked by Python evidence rules over computed correlations (no LLM)."
        if not self.claude.enabled:
            return demo_root_cause(r), AIAttribution(source="demo", note=demo_note)
        if not r.issues:
            return demo_root_cause(r), AIAttribution(source="demo", note="No issues detected by the deterministic engine; Claude was not needed.")
        if claude_note:
            log.info("previous claude step failed (%s); still attempting root cause", claude_note)
        payload_json = json.dumps(_evidence_payload(r), default=str)
        allowed_ids = set(ID_RE.findall(payload_json))
        refs = allowed_references(r)
        prim = primary_issue(r.issues)
        ceiling, strength = issue_ceiling(r, prim.code) if prim else ("medium", 0.0)
        user = (f"<evidence>\n{payload_json}\n</evidence>\n"
                "Confirmed facts (deterministic; do not contradict, do not merely restate):\n- " + "\n- ".join(confirmed_facts(r)) +
                f"\nThe deterministic confidence ceiling for the primary issue ({prim.code if prim else '-'}) is '{ceiling}'. "
                "Produce the root cause analysis following the method in your instructions.")
        feedback = ""
        for attempt in (1, 2):
            try:
                res = self.claude.structured(system=ROOT_CAUSE_SYSTEM, purpose="root_cause", schema=_ClaudeRCA,
                                             user=user + (f"\n\nYour previous answer was rejected: {feedback}" if feedback else ""))
            except ClaudeUnavailable as exc:
                return demo_root_cause(r), AIAttribution(source="claude_error_fallback_demo", model=self.claude.model,
                                                         note=f"Claude unavailable ({exc}); deterministic demo explanation shown instead.")
            out: _ClaudeRCA = res.output  # type: ignore[assignment]
            problems = self._validate(out, r, allowed_ids, refs)
            if problems:
                feedback = " ".join(problems)
                log.warning("root cause attempt %d rejected: %s", attempt, feedback[:300])
                continue
            hyps = []
            for h in out.hypotheses:
                conf, capped = _cap(h.confidence, ceiling)
                hyps.append(ProbableCause(cause=h.cause, confidence=conf, rationale=h.rationale + (f" [Capped from '{h.confidence}' to the deterministic ceiling '{ceiling}'.]" if capped else ""),
                                          supporting_evidence=[x for x in h.supporting_evidence if x in refs],
                                          contradicting_evidence=[x for x in h.contradicting_evidence if x in refs],
                                          how_to_confirm=h.how_to_confirm, confidence_capped=capped))
            overall, overall_capped = _cap(out.confidence, ceiling)
            rca = RootCauseAnalysis(
                summary=out.summary, confirmed_facts=confirmed_facts(r), probable_causes=hyps,
                alternative_explanations=out.alternative_explanations, missing_evidence=out.missing_evidence,
                recommended_actions=[s.action for s in out.next_steps], confidence=overall, assumptions=out.assumptions,
                next_steps=[NextStep(**s.model_dump()) for s in out.next_steps],
                correlations_used=[c for c in out.correlations_used if c in refs],
                confidence_rationale=out.confidence_rationale + (f" [Overall confidence capped at '{ceiling}' (deterministic evidence strength {strength:g}).]" if overall_capped else ""),
                evidence_strength=int(round(strength)),
            )
            return rca, AIAttribution(source="claude", model=res.model, usage=res.usage,
                                      note="Hypotheses generated by Claude from deterministic evidence and correlations; facts, calculations and confidence ceilings are computed by Python.")
        return demo_root_cause(r), AIAttribution(source="claude_error_fallback_demo", model=self.claude.model,
                                                 note=f"Claude output failed validation twice ({feedback[:160]}); deterministic demo explanation shown instead.")

    @staticmethod
    def _validate(out: _ClaudeRCA, r: InvestigationResult, allowed_ids: set[str], refs: set[str]) -> list[str]:
        problems: list[str] = []
        unknown = sorted(set(ID_RE.findall(out.model_dump_json())) - allowed_ids)
        if unknown:
            problems.append(f"It referenced identifiers not present in the evidence: {', '.join(unknown[:5])}. Only use identifiers from the evidence.")
        cited = {x for h in out.hypotheses for x in h.supporting_evidence + h.contradicting_evidence}
        bad_refs = sorted(cited - refs)
        if bad_refs:
            problems.append(f"It cited evidence references that do not exist: {', '.join(bad_refs[:5])}. Copy references exactly from allowed_references.")
        if not any(set(h.supporting_evidence) & refs for h in out.hypotheses):
            problems.append("No hypothesis cites any valid supporting evidence reference.")
        ratio = difflib.SequenceMatcher(None, out.summary.lower(), r.summary.lower()).ratio()
        if ratio >= RESTATEMENT_THRESHOLD:
            problems.append(f"The summary restates the deterministic summary (similarity {ratio:.2f}); interpret and correlate the evidence instead.")
        if len(r.issues) and r.severity in ("medium", "high", "critical") and len(out.hypotheses) < 2:
            problems.append("Provide at least two competing hypotheses for a medium-or-higher severity investigation.")
        return problems
