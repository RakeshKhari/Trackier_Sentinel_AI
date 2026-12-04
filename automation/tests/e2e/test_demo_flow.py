"""The 4-minute demo, executed exactly as presented: open the in-app Demo guide and click each step's link."""
import pytest
from playwright.sync_api import expect

from utilities.config import BASE_URL

pytestmark = pytest.mark.ui


def open_step(page, index: int):
    page.get_by_test_id("open-demo-guide").click()
    expect(page.get_by_test_id("demo-guide")).to_be_visible()
    page.get_by_test_id(f"demo-go-{index}").click()
    expect(page.get_by_test_id("demo-guide")).to_have_count(0)


def test_demo_flow_end_to_end(app_page):
    page = app_page
    page.goto(f"{BASE_URL}/")
    assert page.get_by_test_id("demo-step").count() == 0

    # 0:00 overview + business impact
    open_step(page, 0)
    expect(page.get_by_test_id("business-impact")).to_contain_text("Unattributed advertiser-reported conversions")
    expect(page.get_by_test_id("impact-conversion_shortfall")).to_contain_text("estimate")
    expect(page.get_by_test_id("synthetic-badge")).to_be_visible()

    # 0:35 command center deep link asks the question automatically
    open_step(page, 1)
    expect(page.get_by_test_id("issue-category")).to_have_text("Missing click ID in advertiser postback", timeout=60_000)
    expect(page.locator("text=Routed to")).to_be_visible()  # intent line survives the URL update (regression)

    # 1:15 click trace with break point
    open_step(page, 2)
    expect(page.get_by_test_id("break-point")).to_contain_text("step 5 of 11", timeout=60_000)
    assert page.get_by_test_id("hypothesis").count() >= 2

    # 1:50 validator + observed diff
    open_step(page, 3)
    expect(page.get_by_test_id("validation-findings")).to_contain_text("OBSERVED_PARAM_DROPPED", timeout=60_000)
    expect(page.get_by_test_id("validation-status")).to_have_text("Invalid")

    # 2:30 campaign health CMP004
    open_step(page, 4)
    expect(page.get_by_test_id("anomaly-CVR_DECLINE")).to_contain_text("Conversion rate down")
    page.get_by_test_id("campaign-investigate").click()
    expect(page.get_by_test_id("hypotheses")).to_contain_text("advertiser-side", timeout=60_000)

    # 3:00 reconciliation sample runs automatically
    open_step(page, 5)
    expect(page.get_by_test_id("recon-result")).to_be_visible(timeout=60_000)
    expect(page.get_by_test_id("recon-findings")).to_contain_text("Duplicate transaction ID")

    # 3:35 traffic filtered to CMP008
    open_step(page, 6)
    expect(page.get_by_test_id("segment-classification").first).to_have_text("High-risk pattern", timeout=60_000)

    # 3:50 close on overview
    open_step(page, 7)
    expect(page.get_by_test_id("kpi-grid")).to_be_visible()
