"""Regression tests for the investigation-intelligence upgrade: correlation engine, calibrated root cause,
weighted intent routing, new attribution checks and the evidence-aware postback validator."""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.agents.intent_classifier import IntentClassifierAgent, classify_rules, extract_entities
from app.agents.root_cause import demo_root_cause, issue_ceiling
from app.agents.specialists import CampaignAnalyticsAgent, PostbackValidationAgent
from app.agents.intent_classifier import ExtractedEntities
from app.models.entities import AdvertiserPostback, Click, Conversion, PostbackProfile
from app.services.attribution import AttributionEngine
from app.services.claude_service import ClaudeService
from app.services.correlation import CorrelationEngine
from app.services.postback_validator import validate_postback


def correlated(repo, t, click_id):
    r = AttributionEngine(repo, t).investigate_click(click_id)
    r.correlations = CorrelationEngine(repo, t).correlate(r)
    return r


def corr(r, prefix):
    return next(c for c in r.correlations if c.id.startswith(prefix))


# ---------------------------------------------------------------- correlation engine
def test_missing_click_id_change_point_and_blast_radius(repo, thresholds):
    r = correlated(repo, thresholds, "CLK102")
    cp = corr(r, "corr:changepoint:ADV001")
    assert cp.strength == "strong" and cp.data["params_added"] == ["p1"] and "click_id" in cp.data["params_removed"]
    assert cp.data["first_rejection"].startswith("2026-11-25")
    assert corr(r, "corr:rawvalue").data["matched"] == corr(r, "corr:rawvalue").data["distinct_values"]
    br = corr(r, "corr:blastradius")
    assert br.data["scope"] == "campaign-specific" and br.data["affected"] == ["CMP001"]
    assert corr(r, "corr:convshift:CMP001").strength in ("strong", "moderate")


def test_publisher_failure_isolated_from_peers(repo, thresholds):
    r = correlated(repo, thresholds, "CLK105")
    assert corr(r, "corr:delivery:PUB003").data["outage"] is True
    assert corr(r, "corr:peers:PUB003").data["isolated"] is True


def test_token_failure_is_isolated_not_rotation(repo, thresholds):
    r = correlated(repo, thresholds, "CLK108")
    assert corr(r, "corr:token").data["pattern"] == "isolated"
    rca = demo_root_cause(r)
    assert "single sender" in rca.probable_causes[0].cause.lower()  # evidence re-ranked the playbook


def test_revenue_mismatch_is_outlier(repo, thresholds):
    r = correlated(repo, thresholds, "CLK106")
    assert corr(r, "corr:revenue").data["systematic"] is False
    assert "one-off" in demo_root_cause(r).probable_causes[0].cause


def test_delay_outlier_vs_baseline(repo, thresholds):
    r = correlated(repo, thresholds, "CLK107")
    assert corr(r, "corr:delay").data["outlier"] is True
    assert "one-off" in demo_root_cause(r).probable_causes[0].cause.lower()


def test_duplicate_pattern_distinguishes_retry(repo, thresholds):
    r = correlated(repo, thresholds, "CLK103")
    assert corr(r, "corr:duplicate").data["same_click"] is False
    hyps = demo_root_cause(r).probable_causes
    retry = next(h for h in hyps if "retry" in h.cause.lower())
    assert retry.confidence == "low" and retry.contradicting_evidence


def test_cvr_decline_breadth_and_confidence_limit(repo, thresholds):
    r = CampaignAnalyticsAgent(repo, thresholds).run("campaign_health", ExtractedEntities(campaign_id="CMP004"))
    r.correlations = CorrelationEngine(repo, thresholds).correlate(r)
    assert corr(r, "corr:rejections:CMP004").data["rejected_recent"] == 0
    assert corr(r, "corr:pubbreadth:CMP004").data["broad"] is True
    rca = demo_root_cause(r)
    assert "advertiser-side" in rca.probable_causes[0].cause.lower()
    # an unobservable root cause never reaches 'high', however strong the correlations
    assert rca.confidence == "medium" and issue_ceiling(r, "CVR_DECLINE")[0] == "medium"
    assert "cannot be observed directly" in rca.confidence_rationale


def test_campaign_health_chat_includes_platform_evidence(repo, thresholds):
    r = CampaignAnalyticsAgent(repo, thresholds).run("campaign_health", ExtractedEntities(campaign_id="CMP001"))
    assert {"CVR_DECLINE", "MISSING_CLICK_ID"} <= {i.code for i in r.issues}
    assert r.metrics["platform_side"]["rejected_by_error"]["missing_click_id"] > 0


def test_correlations_returned_through_api(client, analyst):
    inv = client.post("/api/v1/attribution/investigate", headers=analyst, json={"click_id": "CLK102"}).json()
    assert any(c["id"] == "corr:changepoint:ADV001" for c in inv["correlations"])
    rc = inv["root_cause"]
    assert rc["next_steps"] and rc["assumptions"] and rc["confidence_rationale"] and rc["evidence_strength"] >= 3
    assert all(h["rationale"] for h in rc["probable_causes"])


# ---------------------------------------------------------------- intent classifier
@pytest.mark.parametrize("question,workflow", [
    ("Why did CMP001 conversions drop last week?", "campaign_health"),
    ("Is ADV001 losing conversions?", "missing_conversions"),
    ("Are postbacks failing for publisher PUB003?", "publisher_postbacks"),
    ("Which campaigns are dropping?", "declining_campaigns"),
    ("Do advertiser and platform revenue numbers match?", "reconciliation"),
    ("Is there click injection or bot traffic?", "traffic_analysis"),
    ("Is TXN-ADV002-DUP-7781 counted twice?", "transaction_lookup"),
])
def test_weighted_intent_routing(question, workflow):
    assert classify_rules(question, extract_entities(question)).workflow == workflow


def test_intent_reports_alternatives_and_scores():
    q = "Show duplicate transactions and failed postbacks"
    r = classify_rules(q, extract_entities(q))
    assert r.workflow == "duplicate_scan" and "failed_postbacks" in r.alternatives and r.scores["duplicate_scan"] > 0


def test_intent_clarification_when_unrecognised():
    r = classify_rules("asdf qwerty", extract_entities("asdf qwerty"))
    assert r.workflow == "help" and r.clarification and r.confidence == "low"


def test_advertiser_scope_investigation(repo, thresholds):
    r = AttributionEngine(repo, thresholds).investigate_missing_conversions(advertiser_ext="ADV001")
    assert r.entities.advertiser_id == "ADV001" and r.issues[0].code == "MISSING_CLICK_ID"
    assert "advertiser ADV001" in r.title
    assert AttributionEngine(repo, thresholds).investigate_missing_conversions(advertiser_ext="ADV999").issue_category == "Data not found"


class _LowConfClaude(ClaudeService):
    @property
    def enabled(self):
        return True

    def structured(self, *, system, user, schema, purpose, max_tokens=None):
        from app.services.claude_service import ClaudeResult

        assert "SUPERSECRET" not in user  # secrets never reach the LLM
        return ClaudeResult(output=schema.model_validate({"intent": "TRAFFIC_ANOMALY", "workflow": "traffic_analysis", "confidence": "low",
                                                          "rationale": "unsure"}), model="m", usage={}, latency_ms=1)


def test_low_confidence_llm_does_not_override_clear_rules():
    res, _ = IntentClassifierAgent(_LowConfClaude()).run("Find duplicate transaction IDs for https://x.example/p?token=SUPERSECRET")
    assert res.workflow != "traffic_analysis" and "overridden" in res.rationale


def test_chat_persists_masked_message(client, analyst):
    r = client.post("/api/v1/ai/chat", headers=analyst, json={"message": "validate https://ex.example/pb?click_id={click_id}&security_token=SUPERSECRET123"})
    inv_id = r.json()["investigation"]["id"]
    detail = client.get(f"/api/v1/investigations/{inv_id}", headers=analyst).json()
    assert "SUPERSECRET123" not in detail["query"] and "SUPERSECRET123" not in r.text


# ---------------------------------------------------------------- attribution checks (rolled-back fixtures)
@pytest.fixture()
def scratch(db, repo):
    yield db
    db.rollback()


def _add_click(db, cid, at, campaign_id=1, publisher_id=1):
    db.add(Click(tenant_id=1, click_id=cid, campaign_id=campaign_id, publisher_id=publisher_id, ip="1.1.1.1", country="US", user_agent="ua", device="mobile", clicked_at=at))


def _add_conv(db, ref, click_id, txn, at, campaign_id=1, publisher_id=1, status="approved"):
    db.add(Conversion(tenant_id=1, conversion_ref=ref, click_id=click_id, campaign_id=campaign_id, publisher_id=publisher_id, advertiser_id=1,
                      transaction_id=txn, status=status, revenue=Decimal("40"), payout=Decimal("30"), conversion_time=at, created_at=at))


def test_conversion_before_click(scratch, repo, thresholds):
    _add_click(scratch, "CLKT1", datetime(2026, 11, 20, 12))
    _add_conv(scratch, "CNV-T1", "CLKT1", "TXN-T1", datetime(2026, 11, 20, 10))
    scratch.flush()
    r = AttributionEngine(repo, thresholds).investigate_click("CLKT1")
    from app.services.attribution import primary_issue

    assert primary_issue(r.issues).code == "CONVERSION_BEFORE_CLICK"
    assert "NO_POSTBACK" not in [i.code for i in r.issues] and "CONVERSION_WITHOUT_POSTBACK" in [i.code for i in r.issues]
    assert {c.key: c.status for c in r.checks}["conversion_status"] == "fail"


def test_attribution_window_exceeded(scratch, repo, thresholds):
    _add_click(scratch, "CLKT2", datetime(2026, 10, 1, 12))
    _add_conv(scratch, "CNV-T2", "CLKT2", "TXN-T2", datetime(2026, 11, 20, 10))
    scratch.flush()
    assert "ATTRIBUTION_WINDOW_EXCEEDED" in [i.code for i in AttributionEngine(repo, thresholds).investigate_click("CLKT2").issues]


def test_rejected_retry_does_not_override_success(scratch, repo, thresholds):
    # audit #10
    scratch.add(AdvertiserPostback(tenant_id=1, postback_ref="APB-T00001", advertiser_id=1, campaign_ref="CMP001", click_id=None,
                                   transaction_id="TXN-ADV001-90101", amount=Decimal("40"), raw_query="p1=CLK101&txn_id=TXN-ADV001-90101",
                                   received_at=datetime(2026, 11, 20, 11), processing_status="rejected", error_code="missing_click_id"))
    scratch.flush()
    r = AttributionEngine(repo, thresholds).investigate_click("CLK101")
    checks = {c.key: c.status for c in r.checks}
    assert checks["postback_click_id"] == "pass" and checks["click_id_match"] == "pass"
    assert [i.code for i in r.issues] == ["REJECTED_RETRY"] and r.severity == "low"


def test_every_conversion_of_a_click_is_checked(scratch, repo, thresholds):
    # audit #11: second conversion re-using another transaction must be detected
    _add_conv(scratch, "CNV-T3", "CLK101", "TXN-ADV002-DUP-7781", datetime(2026, 11, 21, 10))
    scratch.flush()
    codes = [i.code for i in AttributionEngine(repo, thresholds).investigate_click("CLK101").issues]
    assert "MULTIPLE_CONVERSIONS" in codes


def test_unknown_conversion_status_does_not_crash(scratch, repo, thresholds):
    _add_click(scratch, "CLKT4", datetime(2026, 11, 20, 9))
    _add_conv(scratch, "CNV-T4", "CLKT4", "TXN-T4", datetime(2026, 11, 20, 10), status="on_hold")
    scratch.flush()
    r = AttributionEngine(repo, thresholds).investigate_click("CLKT4")
    assert {c.key: c.status for c in r.checks}["conversion_status"] == "warn"


def test_transaction_without_click_id_field(repo, thresholds):
    # audit #1: used to raise ValueError("unreachable") -> HTTP 500
    r = AttributionEngine(repo, thresholds).investigate_transaction("TXN-ADV001-90102")
    assert r.entities.click_id == "CLK102" and r.issues[0].code == "MISSING_CLICK_ID"


def test_transaction_lookup_api_for_rejected_cluster(client, analyst, db):
    from sqlalchemy import select

    txn = db.scalar(select(AdvertiserPostback.transaction_id).where(AdvertiserPostback.error_code == "missing_click_id",
                                                                     AdvertiserPostback.transaction_id != "TXN-ADV001-90102").limit(1))
    assert client.post("/api/v1/attribution/investigate", headers=analyst, json={"transaction_id": txn}).status_code == 200


# ---------------------------------------------------------------- postback validator
def codes(v):
    return {f.code for f in v.findings}


def test_swapped_and_case_mismatched_macros(repo):
    v = validate_postback("https://n.example/c?click_id={txn_id}&txn_id={click_id}&amount={Amount}&security_token=abcd12345678", repo.profile(1))
    assert {"SWAPPED_MACROS", "MACRO_CASE_MISMATCH"} <= codes(v) and not v.valid


def test_encoded_macro_placeholder_secret_private_host(repo):
    v = validate_postback("https://localhost/c?click_id=%7Bclick_id%7D&txn_id={txn_id}&amount={amount}&security_token=YOUR_TOKEN", repo.profile(1))
    assert {"ENCODED_MACRO", "PLACEHOLDER_SECRET", "PRIVATE_HOST"} <= codes(v)


def test_secrets_never_leak_from_validator(repo):
    url = ("https://user:SUPERSECRET123@n.example/c?click_id={click_id}&txn_id={txn_id}&amount={amount}"
           "&security_token={SECRETVALUE}&api-key=APIKEYVALUE99#token=FRAGSECRET")
    dump = validate_postback(url, repo.profile(1)).model_dump_json()
    for secret in ("SUPERSECRET123", "SECRETVALUE", "APIKEYVALUE99", "FRAGSECRET"):
        assert secret not in dump, secret


def test_suggested_url_keeps_literals_and_encodes_hash(db, repo):
    prof = PostbackProfile(id=999, tenant_id=1, name="lit", integration_type="advertiser", macro_open="{", macro_close="}",
                           fields={"click_id": {"param": "click_id", "macro": "transaction_id", "required": True, "kind": "macro"},
                                   "currency": {"param": "currency", "macro": "", "required": False, "kind": "literal"}})
    v = validate_postback("https://n.example/c?click_id={transaction_id}&currency=EUR&note=a%23b", prof)
    assert "SUSPICIOUS_CLICK_MACRO" not in codes(v)  # HasOffers-style profile: no false positive (audit #15)
    assert "currency=EUR" in v.suggested_url and "note=a%23b" in v.suggested_url


def test_observed_traffic_diff(repo, thresholds):
    agent = PostbackValidationAgent(repo, thresholds)
    url = "https://n.example/c?click_id={click_id}&txn_id={txn_id}&amount={amount}&status={status}&security_token=abcd12345678"
    v1 = agent.validate(url, 1, "ADV001")
    dropped = [f for f in v1.findings if f.code == "OBSERVED_PARAM_DROPPED"]
    assert dropped and dropped[0].parameter == "click_id" and "CMP001" in dropped[0].message
    assert any(f.code == "OBSERVED_NEW_PARAM" and f.parameter == "p1" for f in v1.findings)
    v2 = agent.validate(url, 1, "ADV002")
    assert not {"OBSERVED_PARAM_DROPPED", "OBSERVED_NEW_PARAM"} & codes(v2)  # healthy advertiser: no false positive
    with pytest.raises(LookupError):
        agent.validate(url, 1, "ADV999")


def test_every_issue_code_can_be_explained(repo, thresholds):
    """Regression: issue codes without playbook hypotheses (e.g. validator codes) crashed the demo RCA (HTTP 500)."""
    from app.agents.specialists import validation_to_investigation
    from app.schemas.investigation import InvestigationResult, Issue

    v = PostbackValidationAgent(repo, thresholds).validate(
        "https://localhost/c?click_id={txn_id}&txn_id={click_id}&amount=10&security_token=YOUR_TOKEN", 1, "ADV001")
    rca = demo_root_cause(validation_to_investigation(v))
    assert rca.probable_causes and rca.recommended_actions
    unknown = InvestigationResult(intent="X", workflow="x", title="t", summary="s", severity="medium", confidence="high",
                                  issues=[Issue(code="SOME_NEW_CODE", category="c", title="New finding", description="d", severity="medium")])
    assert demo_root_cause(unknown).probable_causes[0].cause.startswith("New finding")


def test_validate_with_advertiser_and_explanation_api(client, analyst):
    r = client.post("/api/v1/postbacks/validate", headers=analyst, json={
        "url": "https://n.example/c?click_id={click_id}&txn_id={txn_id}&amount={amount}&status={status}&security_token=abcd12345678",
        "profile_id": 1, "advertiser_id": "ADV001", "explain": True})
    assert r.status_code == 200 and r.json()["investigation"]["root_cause"]["probable_causes"]


def test_business_impact_is_derived_from_records(client, viewer, db):
    from sqlalchemy import func, select

    imp = {i["key"]: i for i in client.get("/api/v1/dashboard/overview", headers=viewer).json()["impact"]["items"]}
    rejected = db.scalar(select(func.count()).select_from(AdvertiserPostback).where(AdvertiserPostback.tenant_id == 1,
                                                                                    AdvertiserPostback.processing_status == "rejected"))
    amount = db.scalar(select(func.sum(AdvertiserPostback.amount)).where(AdvertiserPostback.tenant_id == 1, AdvertiserPostback.processing_status == "rejected"))
    assert imp["unattributed_conversions"]["value"] == rejected
    assert Decimal(imp["unattributed_conversions"]["money"]) == Decimal(amount).quantize(Decimal("0.01"))
    assert imp["duplicate_exposure"]["value"] == 1 and imp["duplicate_exposure"]["money"] == "89.90"
    est = imp["conversion_shortfall"]
    assert est["kind"] == "estimate" and "CMP004" in est["detail"] and "Excluded CMP008" in est["detail"]
    assert all(i["kind"] in ("measured", "estimate") for i in imp.values())
