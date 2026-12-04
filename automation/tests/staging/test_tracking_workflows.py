"""Templates for core tracking-platform workflows.

These run ONLY against an explicitly authorized staging environment (QA_STAGING_BASE_URL) and are
read-only/smoke-level by design. Real endpoint paths and selectors must come from the platform's
official documentation; none are assumed here, so each template skips with a clear reason.
"""
import os

import pytest

pytestmark = pytest.mark.staging
STAGING = os.environ.get("QA_STAGING_BASE_URL", "")
WORKFLOWS = ["login", "campaign_creation", "publisher_assignment", "advertiser_configuration", "tracking_link_generation",
             "click_tracking", "conversion_postback", "publisher_postback", "goal_management", "reporting", "revenue_payout_calculation"]


@pytest.mark.parametrize("workflow", WORKFLOWS)
def test_staging_workflow_template(workflow):
    if not STAGING:
        pytest.skip("No authorized staging environment configured (set QA_STAGING_BASE_URL).")
    pytest.skip(f"Template for '{workflow}': requires approved selectors/API contract from official documentation.")
