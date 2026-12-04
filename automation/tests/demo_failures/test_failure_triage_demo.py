"""SYNTHETIC failing tests that demonstrate QA Release Guardian failure triage.

Each test fails on purpose with an error typical of one classification. They do not indicate real defects.
"""
import httpx
import pytest

pytestmark = pytest.mark.synthetic_failure


def test_demo_network_issue():
    httpx.get("http://127.0.0.1:9/unreachable", timeout=1)  # nothing listens on port 9 -> connection refused


def test_demo_configuration_issue(api):
    api.token = "invalid.token"
    r = api.get("/campaigns")
    assert r.status_code == 200, f"Expected 200 but got {r.status_code} Unauthorized - check QA credentials/role configuration"


def test_demo_test_data_issue(api):
    clicks = {c["click_id"]: c for c in api.get("/attribution/clicks?click_id=CLK555").json()["items"]}
    clicks["CLK555"]  # KeyError: referenced click is not present in seed data


def test_demo_application_defect(api):
    inv = api.get("/attribution/CLK101").json()
    assert inv["issue_category"] == "Missing click ID in advertiser postback", "Simulated expectation mismatch (synthetic defect)"


def test_demo_passing_control(api):
    assert api.get("/health").status_code == 200
