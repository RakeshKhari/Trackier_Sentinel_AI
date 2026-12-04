"""End-to-end journeys 1-5 against the local demo application (synthetic data)."""
from pathlib import Path

import pytest
from playwright.sync_api import expect

from pages.sentinel import AttributionPage, CampaignPage, CommandCenterPage, PostbackPage, ReconciliationPage

pytestmark = pytest.mark.ui
DEMO_DATA = Path(__file__).resolve().parents[3] / "demo_data" / "reconciliation"


def test_journey1_attribution_missing_click_id(app_page):
    AttributionPage(app_page).nav("nav-attribution")
    page = AttributionPage(app_page).investigate_click("CLK102")
    expect(page.issue_category).to_have_text("Missing click ID in advertiser postback")
    assert page.check_status("postback_click_id") == "fail"
    assert page.check_status("click_exists") == "pass"
    expect(app_page.get_by_test_id("confirmed-facts")).to_contain_text("p1")
    expect(app_page.get_by_test_id("recommended-actions")).to_contain_text("macro mapping")
    expect(app_page.get_by_test_id("ai-source-badge")).to_be_visible()
    # reasoning, not summarisation: competing hypotheses, correlations and a justified confidence
    assert app_page.get_by_test_id("hypothesis").count() >= 2
    expect(app_page.get_by_test_id("correlations")).to_contain_text("Integration change point")
    expect(app_page.get_by_test_id("confidence-rationale")).to_contain_text("evidence strength")


def test_journey2_invalid_postback_url(app_page):
    PostbackPage(app_page).nav("nav-postbacks")
    PostbackPage(app_page).validate("https://network.example/conversion?click_id={p1}&amount={amount}")
    expect(app_page.get_by_test_id("validation-status")).to_have_text("Invalid")
    findings = app_page.get_by_test_id("validation-findings")
    expect(findings).to_contain_text("SUSPICIOUS_MAPPING")
    expect(findings).to_contain_text("MISSING_REQUIRED")
    expect(app_page.get_by_test_id("missing-params")).to_contain_text("transaction_id")
    expect(app_page.get_by_test_id("suggested-url")).to_contain_text("click_id={click_id}")


def test_journey2b_observed_traffic_diff(app_page):
    page = PostbackPage(app_page).open()
    app_page.get_by_test_id("advertiser-select").select_option("ADV001")
    page.validate("https://network.example/conversion?click_id={click_id}&txn_id={txn_id}&amount={amount}&status={status}&security_token=a1b2c3d4e5f6", "1")
    expect(app_page.get_by_test_id("validation-findings")).to_contain_text("OBSERVED_PARAM_DROPPED")
    expect(app_page.get_by_test_id("observed-params")).to_contain_text("p1")


def test_journey3_campaign_health_anomaly(app_page):
    CampaignPage(app_page).nav("nav-campaigns")
    CampaignPage(app_page).select("CMP004")
    expect(app_page.get_by_test_id("health-status")).to_have_text("critical")
    expect(app_page.get_by_test_id("anomaly-CVR_DECLINE")).to_contain_text("Conversion rate down")
    expect(app_page.get_by_test_id("campaign-kpis")).to_contain_text("CVR")


def test_journey4_reconciliation_upload(app_page):
    ReconciliationPage(app_page).nav("nav-reconciliation")
    ReconciliationPage(app_page).upload_and_run(DEMO_DATA / "advertiser_conversions.csv", DEMO_DATA / "platform_conversions.csv")
    disc = app_page.get_by_test_id("recon-discrepancy")
    expect(disc).to_be_visible()
    import re

    nums = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", disc.inner_text())]
    assert nums and nums[0] > 0
    expect(app_page.get_by_test_id("recon-findings")).to_contain_text("Duplicate transaction ID")
    app_page.get_by_test_id("recon-filter").select_option("missing_click_id")
    expect(app_page.get_by_test_id("recon-items")).to_contain_text("TXN-ADV001-90102")


def test_journey5_command_center_missing_conversions(app_page):
    CommandCenterPage(app_page).nav("nav-command-center")
    CommandCenterPage(app_page).ask("Why are conversions missing for campaign CMP001?")
    expect(app_page.get_by_test_id("issue-category")).to_have_text("Missing click ID in advertiser postback")
    expect(app_page.get_by_test_id("investigation-summary")).to_contain_text("CMP001")
    expect(app_page.get_by_test_id("root-cause-summary")).to_be_visible()
    expect(app_page.get_by_test_id("chat-answer")).to_have_count(1)


def test_navigation_all_pages_render(app_page):
    for tid in ["nav-overview", "nav-command-center", "nav-attribution", "nav-postbacks", "nav-campaigns", "nav-traffic",
                "nav-reconciliation", "nav-qa", "nav-history", "nav-settings"]:
        app_page.get_by_test_id(tid).first.click()
        expect(app_page.locator("h1")).to_be_visible()
        expect(app_page.get_by_test_id("error-state")).to_have_count(0)
