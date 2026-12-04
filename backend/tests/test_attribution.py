"""Attribution Detective: deterministic expected outcomes for every injected scenario."""
from app.services.attribution import AttributionEngine


def checks(res):
    return {c.key: c.status for c in res.checks}


def codes(res):
    return [i.code for i in res.issues]


def test_healthy_click_full_lifecycle(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK101")
    assert res.issues == []
    assert all(c.status == "pass" for c in res.checks)
    assert len(res.checks) == 11
    assert res.severity == "info"


def test_scenario1_missing_click_id(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("clk102")  # case-insensitive input
    assert codes(res) == ["MISSING_CLICK_ID"]
    c = checks(res)
    assert c["click_exists"] == "pass" and c["advertiser_postback"] == "pass"
    assert c["postback_click_id"] == "fail" and c["click_id_match"] == "fail"
    assert c["conversion_status"] == "fail"
    assert "'p1'" in res.issues[0].description
    assert res.issue_category == "Missing click ID in advertiser postback"
    assert res.entities.campaign_id == "CMP001" and res.entities.publisher_id == "PUB001"


def test_scenario2_duplicate_transaction(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK103")
    assert "DUPLICATE_TRANSACTION" in codes(res)
    assert checks(res)["transaction_unique"] == "fail"
    scan = AttributionEngine(repo, thresholds).duplicate_scan()
    assert scan.metrics["duplicate_transactions"] == 1
    assert scan.tables["duplicates"][0]["transaction_id"] == "TXN-ADV002-DUP-7781"


def test_duplicate_scope_none_disables_detection(repo, thresholds):
    t = thresholds.model_copy(update={"txn_uniqueness_scope": "none"})
    adv = repo.advertiser_by_ext("ADV002")
    original = adv.txn_uniqueness_scope
    adv.txn_uniqueness_scope = None  # fall back to tenant scope
    try:
        assert AttributionEngine(repo, t).duplicate_scan().metrics["duplicate_transactions"] == 0
    finally:
        adv.txn_uniqueness_scope = original


def test_scenario3_publisher_postback_failure(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK105")
    assert codes(res) == ["PUBLISHER_POSTBACK_FAILED"]
    assert checks(res)["conversion_status"] == "pass"
    assert checks(res)["publisher_postback_success"] == "fail"


def test_scenario5_revenue_mismatch(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK106")
    assert codes(res) == ["REVENUE_MISMATCH"]
    assert "+20.00" in res.issues[0].description


def test_scenario6_delayed_postback(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK107")
    assert codes(res) == ["DELAYED_POSTBACK"]
    # widening the configured window removes the finding
    wide = thresholds.model_copy(update={"postback_delay_window_hours": 100})
    assert AttributionEngine(repo, wide).investigate_click("CLK107").issues == []


def test_scenario7_invalid_token(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK108")
    assert codes(res) == ["INVALID_TOKEN"]
    assert res.issue_category == "Authentication/configuration issue"
    raw = [e.data.get("raw_query_masked", "") for e in res.evidence if e.source == "advertiser_postbacks"][0]
    assert "****" in raw  # token never exposed


def test_scenario8_unknown_click_id(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK999999")
    assert codes(res) == ["UNKNOWN_CLICK_ID"]
    assert checks(res)["click_exists"] == "fail"


def test_scenario9_campaign_mismatch(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK109")
    assert codes(res)[0] == "CAMPAIGN_MISMATCH"
    assert checks(res)["campaign_mapping"] == "fail"


def test_pending_conversion(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK110")
    assert codes(res) == ["CONVERSION_PENDING"]
    assert checks(res)["conversion_status"] == "warn"


def test_unknown_click_with_no_evidence(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_click("CLK424242")
    assert codes(res) == ["CLICK_NOT_FOUND"]


def test_missing_conversions_for_campaign_cluster(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_missing_conversions("CMP001")
    assert res.issues[0].code == "MISSING_CLICK_ID"
    assert res.metrics["rejected_by_error"] == {"missing_click_id": res.metrics["rejected_postbacks"]}
    assert res.metrics["recent_cvr_pct"] < res.metrics["baseline_cvr_pct"]


def test_cvr_decline_without_postback_errors(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_missing_conversions("CMP004")
    assert [i.code for i in res.issues] == ["CVR_DECLINE"]


def test_publisher_upstream_attribution_failure(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_publisher_postbacks("PUB001")
    assert res.metrics["unattributed_upstream"] >= 1
    assert any(i.category == "Upstream attribution failure" for i in res.issues)


def test_publisher_delivery_failure(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_publisher_postbacks("PUB003")
    assert res.issues[0].code == "PUBLISHER_POSTBACK_FAILED"
    assert res.metrics["failed"] >= 1


def test_unknown_campaign_returns_not_found(repo, thresholds):
    res = AttributionEngine(repo, thresholds).investigate_missing_conversions("CMP999")
    assert res.issue_category == "Data not found"
