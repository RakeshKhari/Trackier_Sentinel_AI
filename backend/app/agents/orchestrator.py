"""Orchestrator: classify -> retrieve -> investigate (deterministic) -> root cause (Claude/demo) -> respond -> persist.

A straightforward modular pipeline (no LangGraph needed). Every agent has typed inputs/outputs; a failure
in one agent is reported explicitly rather than silently filled in by another.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.data_retrieval import DataRetrievalAgent
from app.agents.intent_classifier import ExtractedEntities, IntentClassifierAgent, IntentResult, mask_message
from app.core.masking import mask_url
from app.agents.response import HELP_TEXT, ResponseAgent
from app.agents.root_cause import RootCauseAgent
from app.agents.specialists import AttributionInvestigationAgent, CampaignAnalyticsAgent, PostbackValidationAgent
from app.core.security import Principal
from app.core.data_source import get_data_source
from app.core.tenant_settings import get_thresholds
from app.models.entities import ReconciliationRun, TestExecution
from app.repositories.tracking import TrackingRepository
from app.schemas.investigation import Entities, Evidence, InvestigationResult, Issue, max_severity
from app.services.claude_service import get_claude_service
from app.services.correlation import CorrelationEngine
from app.services.investigations import save_investigation

log = logging.getLogger("sentinel.orchestrator")


class Orchestrator:
    def __init__(self, db: Session, principal: Principal):
        self.db = db
        self.principal = principal
        self.repo = TrackingRepository(db, principal.tenant_id)
        self.t = get_thresholds(db, principal.tenant_id)
        self.claude = get_claude_service()

    # ---------------------------------------------------------------- public entry points
    def chat(self, message: str, overrides: dict | None = None, conversation_id: str | None = None) -> tuple[InvestigationResult, IntentResult]:
        intent, note = IntentClassifierAgent(self.claude).run(message, overrides)
        result = self.route(intent)
        if intent.clarification:
            result.recommended_actions = [intent.clarification] + result.recommended_actions
        result = self.explain(result, note)
        safe_intent = intent.model_copy(update={"entities": intent.entities.model_copy(
            update={"postback_url": mask_url(intent.entities.postback_url) if intent.entities.postback_url else None})})
        # never persist raw secrets that users paste into chat (audit #9)
        return save_investigation(self.db, self.principal, mask_message(message), result, conversation_id), safe_intent

    def explain(self, result: InvestigationResult, note: str | None = None) -> InvestigationResult:
        # deterministic cross-record correlation happens BEFORE any explanation is generated
        result.correlations = CorrelationEngine(self.repo, self.t).correlate(result)
        rca, ai = RootCauseAgent(self.claude).run(result, note)
        return ResponseAgent().finalize(result, rca, ai, get_data_source(self.db, self.principal.tenant_id).label)

    def run_and_save(self, query: str, result: InvestigationResult) -> InvestigationResult:
        return save_investigation(self.db, self.principal, query, self.explain(result))

    # ---------------------------------------------------------------- routing
    def route(self, intent: IntentResult) -> InvestigationResult:
        ent = intent.entities
        ctx = DataRetrievalAgent(self.repo).resolve(ent)
        missing = [r for r in ctx.unresolved if r.kind != "click"]  # unknown clicks are themselves evidence
        if missing:
            r = missing[0]
            return InvestigationResult(intent=intent.intent, workflow=intent.workflow, title=f"{r.kind.title()} {r.requested} not found",
                                       summary=f"No {r.kind} with ID {r.requested} exists for your tenant. Check the ID or choose one from the Campaigns list.",
                                       severity="info", confidence="high", issue_category="Data not found",
                                       entities=Entities(**{f"{r.kind}_id": r.requested}) if r.kind in ("campaign", "publisher", "advertiser") else Entities())
        wf = intent.workflow
        if intent.intent == "ATTRIBUTION_INVESTIGATION" or wf == "duplicate_scan":
            return AttributionInvestigationAgent(self.repo, self.t).run(wf, ent)
        if intent.intent == "POSTBACK_VALIDATION":
            return PostbackValidationAgent(self.repo, self.t).run(wf, ent)
        if intent.intent in ("CAMPAIGN_HEALTH", "TRAFFIC_ANOMALY"):
            return CampaignAnalyticsAgent(self.repo, self.t).run(wf, ent)
        if intent.intent == "CONVERSION_RECONCILIATION":
            return self._reconciliation_summary()
        if intent.intent == "QA_FAILURE_ANALYSIS":
            return self._qa_summary()
        return InvestigationResult(intent="GENERAL_HELP", workflow="help", title="How can I help?", summary=HELP_TEXT,
                                   severity="info", confidence="high", issue_category="Help")

    def _reconciliation_summary(self) -> InvestigationResult:
        run = self.db.scalar(select(ReconciliationRun).where(ReconciliationRun.tenant_id == self.principal.tenant_id)
                             .order_by(ReconciliationRun.created_at.desc()).limit(1))
        if run is None:
            from app.services.reconciliation import build_sample_datasets, reconcile, rows_from_dicts

            adv, plat = build_sample_datasets(self.db, self.principal.tenant_id)
            if not adv or not plat:
                return InvestigationResult(intent="CONVERSION_RECONCILIATION", workflow="reconciliation", title="Conversion reconciliation",
                                           summary="No conversion data is available to reconcile for this tenant.", severity="info", confidence="high")
            res = reconcile(rows_from_dicts(adv, "advertiser"), rows_from_dicts(plat, "platform"), self.repo, self.t)
            run = ReconciliationRun(tenant_id=self.principal.tenant_id, user_id=self.principal.user_id, source="sample",
                                    advertiser_filename="advertiser_conversions.csv (synthetic sample)",
                                    platform_filename="platform_conversions.csv (synthetic sample)",
                                    summary=res.summary, items=[i.model_dump(mode="json") for i in res.items])
            self.db.add(run)
            self.db.commit()
        s = run.summary
        issues = [Issue(code="RECONCILIATION_GAP", category="Financial reconciliation discrepancy",
                        title=f"{b['label']}: {b['count']}", description=f"{b['count']} advertiser transaction(s) not matched to an approved platform conversion: {b['label'].lower()}.",
                        severity="high" if b["key"] in ("missing_click_id", "unmatched_click_id", "postback_rejected_auth") else "medium" if b["key"] in ("unmatched_transaction", "unknown") else "low")
                  for b in s["breakdown"] if b["count"]]
        issues += [Issue(code="DUPLICATE_TRANSACTION" if f["key"] == "duplicate_transaction" else "REVENUE_MISMATCH" if f["key"] in ("revenue_mismatch", "payout_mismatch") else "RECONCILIATION_FINDING",
                         category="Reconciliation finding", title=f"{f['label']}: {f['count']}", description=f"{f['count']} transaction(s) flagged: {f['label'].lower()}.",
                         severity="medium") for f in s["findings"] if f["count"] and f["key"] not in ("status_mismatch",)]
        return InvestigationResult(
            intent="CONVERSION_RECONCILIATION", workflow="reconciliation", title=f"Conversion reconciliation (run {run.id[:8]})",
            summary=(f"Advertiser reported {s['advertiser_unique_transactions']} unique conversions; {s['matched_approved']} match approved platform conversions. "
                     f"Discrepancy: {s['discrepancy']} ({s['discrepancy_pct']}%), broken down as " +
                     ", ".join(f"{b['label'].lower()} {b['count']}" for b in s["breakdown"] if b["count"]) + "."),
            severity=max_severity(issues), confidence="high", issue_category="Financial reconciliation discrepancy" if issues else "Reconciled",
            issues=issues, metrics=s, tables={"breakdown": s["breakdown"], "findings": s["findings"]},
            evidence=[Evidence(source="reconciliation_runs", reference=f"recon:{run.id}", label="Reconciliation run", observed_at=run.created_at,
                               data={"source": run.source, "advertiser_file": run.advertiser_filename, "platform_file": run.platform_filename})],
        )

    def _qa_summary(self) -> InvestigationResult:
        last = self.db.scalar(select(TestExecution.run_id).where(TestExecution.tenant_id == self.principal.tenant_id)
                              .order_by(TestExecution.started_at.desc()).limit(1))
        if not last:
            return InvestigationResult(intent="QA_FAILURE_ANALYSIS", workflow="qa_failures", title="QA Release Guardian",
                                       summary="No automated test executions have been recorded yet. Run a suite from QA Release Guardian.",
                                       severity="info", confidence="high")
        rows = list(self.db.scalars(select(TestExecution).where(TestExecution.tenant_id == self.principal.tenant_id, TestExecution.run_id == last)))
        failed = [r for r in rows if r.status in ("failed", "error")]
        issues = [Issue(code="QA_FAILURE", category=f"QA: {r.classification or 'unknown'}", title=r.test_name,
                        description=(r.explanation or {}).get("summary") or (r.error_message or "")[:300], severity="high" if r.classification == "application_defect" else "medium")
                  for r in failed]
        return InvestigationResult(
            intent="QA_FAILURE_ANALYSIS", workflow="qa_failures", title=f"Latest QA run {last[:8]}",
            summary=f"Latest run executed {len(rows)} test(s): {sum(r.status == 'passed' for r in rows)} passed, {len(failed)} failed/errored.",
            severity=max_severity(issues), confidence="high", issue_category="Test failures" if failed else "All passed", issues=issues,
            tables={"tests": [{"test": r.test_name, "suite": r.suite, "status": r.status, "classification": r.classification, "duration_ms": r.duration_ms} for r in rows]},
        )


def entities_from(**kw) -> ExtractedEntities:
    return ExtractedEntities(**kw)
