"""Agent 7 - Response Generation Agent: merges deterministic findings + RCA into the final, validated result."""
from __future__ import annotations

from app.schemas.investigation import AIAttribution, InvestigationResult, RootCauseAnalysis

HELP_TEXT = (
    "I can investigate affiliate tracking issues using your tenant's data. Try: 'Investigate click ID CLK102', "
    "'Why are conversions missing for campaign CMP001?', 'Find duplicate transaction IDs', "
    "'Why is publisher PUB003 not receiving postbacks?', 'Show campaigns with declining conversion rates', "
    "'Find suspicious traffic spikes', 'Compare advertiser and platform conversions', or paste a postback URL to validate it."
)


class ResponseAgent:
    def finalize(self, r: InvestigationResult, rca: RootCauseAnalysis | None, ai: AIAttribution, data_origin: str = "synthetic") -> InvestigationResult:
        r.root_cause = rca
        merged: list[str] = []
        for a in (rca.recommended_actions if rca else []) + r.recommended_actions:
            if a and a not in merged:
                merged.append(a)
        r.recommended_actions = merged[:8]
        if rca and r.issues:
            r.confidence = rca.confidence if r.confidence == "high" else r.confidence
        r.ai = ai
        r.data_origin = data_origin
        # Validate the final object end-to-end before it leaves the agent layer
        return InvestigationResult.model_validate(r.model_dump())
