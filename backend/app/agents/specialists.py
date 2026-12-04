"""Agents 3-5 - Attribution Investigation, Postback Validation and Campaign Analytics agents.

Each agent maps a routed request onto deterministic engines and returns an InvestigationResult.
"""
from __future__ import annotations

from app.agents.intent_classifier import ExtractedEntities
from app.analytics.campaign_health import CampaignHealth, evaluate_all, evaluate_campaign
from app.analytics.traffic import TrafficReport, analyze_traffic
from app.core.tenant_settings import TenantThresholds
from app.repositories.tracking import TrackingRepository
from app.schemas.investigation import Entities, Evidence, InvestigationResult, Issue, max_severity
from app.services.attribution import AttributionEngine, _not_found
from app.services.postback_validator import PostbackValidationResult, compare_with_observed, validate_postback


class AttributionInvestigationAgent:
    def __init__(self, repo: TrackingRepository, t: TenantThresholds):
        self.engine = AttributionEngine(repo, t)

    def run(self, workflow: str, ent: ExtractedEntities) -> InvestigationResult:
        if workflow == "click_lifecycle" and ent.click_id:
            return self.engine.investigate_click(ent.click_id)
        if workflow == "transaction_lookup" and ent.transaction_id:
            return self.engine.investigate_transaction(ent.transaction_id)
        if workflow == "duplicate_scan":
            return self.engine.duplicate_scan()
        if workflow == "publisher_postbacks":
            return self.engine.investigate_publisher_postbacks(ent.publisher_id)
        if workflow == "failed_postbacks":
            return self.engine.failed_postbacks()
        return self.engine.investigate_missing_conversions(ent.campaign_id, ent.publisher_id, ent.advertiser_id)


class PostbackValidationAgent:
    def __init__(self, repo: TrackingRepository, t: TenantThresholds):
        self.repo = repo
        self.attr = AttributionEngine(repo, t)

    def validate(self, url: str, profile_id: int | None, advertiser_ext: str | None = None) -> PostbackValidationResult:
        profile = self.repo.profile(profile_id) if profile_id else None
        if profile_id and profile is None:
            raise LookupError("Integration profile not found")
        result = validate_postback(url, profile)
        if advertiser_ext:
            adv = self.repo.advertiser_by_ext(advertiser_ext)
            if adv is None:
                raise LookupError("Advertiser not found")
            result = compare_with_observed(result, profile, self.repo.postbacks(advertiser_id=adv.id), adv.external_id)
        return result

    def run(self, workflow: str, ent: ExtractedEntities, profile_id: int | None = None) -> InvestigationResult:
        if workflow == "validate_url" and ent.postback_url:
            profile_id = profile_id or self._default_profile(ent)
            v = self.validate(ent.postback_url, profile_id, ent.advertiser_id)
            return validation_to_investigation(v)
        if workflow == "publisher_postbacks" or ent.publisher_id:
            return self.attr.investigate_publisher_postbacks(ent.publisher_id)
        return self.attr.failed_postbacks()

    def _default_profile(self, ent: ExtractedEntities) -> int | None:
        adv = self.repo.advertiser_by_ext(ent.advertiser_id) if ent.advertiser_id else None
        if adv and adv.postback_profile_id:
            return adv.postback_profile_id
        adv_profiles = [p for p in self.repo.profiles() if p.integration_type == "advertiser"]
        return adv_profiles[0].id if adv_profiles else None


def validation_to_investigation(v: PostbackValidationResult) -> InvestigationResult:
    sev_map = {"error": "high", "warning": "medium", "info": "info"}
    issues = [Issue(code=f.code, category="Postback configuration", title=f.code.replace("_", " ").title(), description=f.message,
                    severity=sev_map[f.level]) for f in v.findings if f.level != "info"]
    return InvestigationResult(
        intent="POSTBACK_VALIDATION", workflow="validate_url", title="Postback URL validation", summary=v.summary,
        severity=max_severity(issues), confidence="high", issue_category="Postback configuration" if issues else "Valid configuration",
        issues=issues, metrics={"score": v.score, "valid": v.valid, "missing_required": v.missing_required, "profile": v.profile_name},
        tables={"parameters": [p.model_dump() for p in v.parameters], "findings": [f.model_dump() for f in v.findings],
                **({"observed_parameters": v.observed["params"]} if v.observed and v.observed.get("params") else {})},
        evidence=[Evidence(source="postback_validator", reference="url", label="Validated URL (secrets masked)", data={"url_masked": v.url_masked,
                                                                                                                      "suggested_url": v.suggested_url})],
        recommended_actions=[f.suggestion for f in v.findings if f.suggestion][:6],
    )


def health_to_investigation(h: CampaignHealth) -> InvestigationResult:
    sev = {"critical": "critical", "high": "high", "medium": "medium", "low": "low"}
    issues = [Issue(code=a.code, category="Campaign anomaly requiring investigation" if a.severity in ("critical", "high") else "Campaign anomaly",
                    title=a.title, description=a.description, severity=sev.get(a.severity, "medium")) for a in h.anomalies]
    summary = (f"{h.campaign_id} ({h.name}) is {h.status.replace('_', ' ')}" + (f" with health score {h.health_score}/100. " if h.health_score is not None else " (too little data to score). ")
               + (" ".join(a.description for a in h.anomalies[:2]) if h.anomalies else "No anomalies against its own baseline."))
    actions = [s for a in h.anomalies for s in a.next_steps][:6]
    return InvestigationResult(
        intent="CAMPAIGN_HEALTH", workflow="campaign_health", title=f"Campaign health - {h.campaign_id}", summary=summary,
        entities=Entities(campaign_id=h.campaign_id, campaign_name=h.name, advertiser_id=h.advertiser_id, advertiser_name=h.advertiser_name),
        severity=max_severity(issues), confidence="high" if h.status != "insufficient_data" else "low",
        issue_category=issues[0].category if issues else "Healthy", issues=issues,
        metrics={"health_score": h.health_score, "status": h.status, "totals": h.totals, "recent": h.recent, "baseline": h.baseline, "window": h.window},
        tables={"daily": h.daily[-14:], "anomalies": [a.model_dump(mode="json") for a in h.anomalies]},
        evidence=[Evidence(source="campaign_metrics", reference=f"metric:{h.campaign_id}:{h.window['recent_start']}..{h.window['end']}",
                           label="Recent vs baseline roll-up", data={"recent": h.recent, "baseline": h.baseline})],
        recommended_actions=actions,
    )


def campaign_investigation(repo: TrackingRepository, t: TenantThresholds, h: CampaignHealth) -> InvestigationResult:
    """Campaign health + platform-side attribution evidence, so explanations can tell tracking faults from funnel changes."""
    res = health_to_investigation(h)
    missing = AttributionEngine(repo, t).investigate_missing_conversions(h.campaign_id)
    res.issues += [i for i in missing.issues if i.code not in {x.code for x in res.issues}]
    res.evidence += missing.evidence
    res.tables["rejected_postbacks"] = missing.tables.get("rejected_postbacks", [])
    res.metrics["platform_side"] = {k: missing.metrics.get(k) for k in ("rejected_postbacks", "postbacks_total", "rejected_by_error")}
    return res


class CampaignAnalyticsAgent:
    def __init__(self, repo: TrackingRepository, t: TenantThresholds):
        self.repo, self.t = repo, t

    def health(self, campaign_ext: str) -> CampaignHealth | None:
        camp = self.repo.campaign_by_ext(campaign_ext)
        if not camp:
            return None
        all_rows = self.repo.metrics()
        end = max((r.day for r in all_rows), default=None)
        return evaluate_campaign(camp, [r for r in all_rows if r.campaign_id == camp.id], self.repo, self.t, end)

    def traffic(self, ent: ExtractedEntities) -> TrafficReport:
        return analyze_traffic(self.repo, self.t, ent.campaign_id, ent.publisher_id)

    def run(self, workflow: str, ent: ExtractedEntities) -> InvestigationResult:
        if workflow == "traffic_analysis":
            try:
                return traffic_to_investigation(self.traffic(ent))
            except LookupError as exc:
                return _not_found("entity", str(exc))
        if ent.campaign_id:
            h = self.health(ent.campaign_id)
            return campaign_investigation(self.repo, self.t, h) if h else _not_found("campaign", ent.campaign_id)
        all_h = evaluate_all(self.repo, self.t)
        flagged = [h for h in all_h if h.anomalies]
        declining = [h for h in all_h if any(a.code in ("CVR_DECLINE", "CONVERSIONS_DROP") for a in h.anomalies)]
        issues = []
        for h in sorted(declining, key=lambda h: h.health_score if h.health_score is not None else 101):
            a = next(a for a in h.anomalies if a.code in ("CVR_DECLINE", "CONVERSIONS_DROP"))
            clicks_up = (h.recent["clicks"] / max(h.window["recent_days"], 1)) > (h.baseline["clicks"] / max(h.window["baseline_days"], 1))
            issues.append(Issue(code="CVR_DECLINE", category="Campaign anomaly requiring investigation",
                                title=f"{h.campaign_id}: {a.title}" + (" while clicks increased" if clicks_up else ""),
                                description=f"{h.campaign_id} ({h.name}): {a.description}", severity="critical" if a.severity == "critical" else "high"))
        return InvestigationResult(
            intent="CAMPAIGN_HEALTH", workflow="declining_campaigns", title="Campaigns with unusual performance changes",
            summary=(f"{len(declining)} campaign(s) show a statistically significant conversion decline: " + ", ".join(h.campaign_id for h in declining) + ". "
                     f"{len(flagged)} of {len(all_h)} campaigns have at least one anomaly.") if declining else f"No campaign shows a significant conversion decline; {len(flagged)} have other anomalies.",
            severity=max_severity(issues), confidence="high", issue_category="Campaign anomaly requiring investigation" if issues else "Healthy",
            issues=issues,
            tables={"campaigns": [{"campaign_id": h.campaign_id, "name": h.name, "status": h.status, "health_score": h.health_score,
                                   "recent_cvr_pct": h.recent["cvr_pct"], "baseline_cvr_pct": h.baseline["cvr_pct"],
                                   "anomalies": ", ".join(a.code for a in h.anomalies)} for h in sorted(all_h, key=lambda h: h.health_score if h.health_score is not None else 101)]},
        )


def traffic_to_investigation(r: TrafficReport) -> InvestigationResult:
    flagged = [s for s in r.segments if s.classification in ("Unusual", "Requires investigation", "High-risk pattern")]
    sev = {"High-risk pattern": "high", "Requires investigation": "medium", "Unusual": "low"}
    issues = [Issue(code="TRAFFIC_ANOMALY", category=f"Traffic: {s.classification}", title=f"{s.publisher_id} on {s.campaign_id}: {s.classification}",
                    description=f"{s.publisher_id} ({s.publisher_name}) on {s.campaign_id}: " + "; ".join(x.detail for x in s.signals), severity=sev[s.classification])
              for s in flagged]
    ev = [Evidence(source="clicks", reference=f"segment:{s.publisher_id}:{s.campaign_id}:{x.code}", label=x.title, data=x.evidence | {"detail": x.detail})
          for s in flagged for x in s.signals]
    top = flagged[0] if flagged else None
    return InvestigationResult(
        intent="TRAFFIC_ANOMALY", workflow="traffic_analysis", title="Traffic anomaly investigation",
        summary=(f"{len(flagged)} publisher/campaign segment(s) show unusual traffic. Highest: {top.publisher_id} on {top.campaign_id} "
                 f"classified '{top.classification}' with {len(top.signals)} independent signal(s). {top.explanation}") if top else "No traffic segments exceeded configured thresholds.",
        entities=Entities(publisher_id=top.publisher_id, publisher_name=top.publisher_name, campaign_id=top.campaign_id, campaign_name=top.campaign_name) if top else Entities(),
        severity=max_severity(issues), confidence="medium", issue_category=f"Traffic: {top.classification}" if top else "Normal",
        issues=issues, evidence=ev, metrics={"totals": r.totals, "classification_counts": r.classification_counts},
        tables={"segments": [{"publisher_id": s.publisher_id, "campaign_id": s.campaign_id, "clicks": s.clicks, "conversions": s.conversions,
                              "classification": s.classification, "signals": ", ".join(x.code for x in s.signals)} for s in flagged]},
    )
