"""Page objects using approved data-testid selectors only."""
from __future__ import annotations

from pathlib import Path

from playwright.sync_api import Page, expect

from utilities.config import BASE_URL


class BasePage:
    path = "/"

    def __init__(self, page: Page):
        self.page = page

    def open(self):
        self.page.goto(f"{BASE_URL}{self.path}")
        return self

    def nav(self, test_id: str):
        self.page.get_by_test_id(test_id).first.click()
        return self


class AttributionPage(BasePage):
    path = "/attribution"

    def investigate_click(self, click_id: str):
        self.page.get_by_test_id("click-id-input").fill(click_id)
        self.page.get_by_test_id("investigate-button").click()
        self.page.get_by_test_id("investigation-result").wait_for()
        return self

    @property
    def issue_category(self):
        return self.page.get_by_test_id("issue-category")

    def check_status(self, key: str) -> str | None:
        return self.page.get_by_test_id(f"check-{key}").get_attribute("data-status")


class PostbackPage(BasePage):
    path = "/postbacks"

    def validate(self, url: str, profile_id: str = "1"):
        self.page.get_by_test_id("postback-url").fill(url)
        self.page.get_by_test_id("profile-select").select_option(profile_id)
        self.page.get_by_test_id("validate-button").click()
        self.page.get_by_test_id("validation-result").wait_for()
        return self


class CampaignPage(BasePage):
    path = "/campaigns"

    def select(self, campaign_id: str):
        self.page.get_by_test_id(f"campaign-{campaign_id}").click()
        expect(self.page.get_by_test_id("campaign-title")).to_be_visible()
        return self


class ReconciliationPage(BasePage):
    path = "/reconciliation"

    def upload_and_run(self, adv: Path, plat: Path):
        self.page.get_by_test_id("adv-file").set_input_files(str(adv))
        self.page.get_by_test_id("plat-file").set_input_files(str(plat))
        self.page.get_by_test_id("run-reconciliation").click()
        self.page.get_by_test_id("recon-result").wait_for(timeout=60_000)
        return self


class CommandCenterPage(BasePage):
    path = "/command-center"

    def ask(self, question: str):
        self.page.get_by_test_id("chat-input").fill(question)
        self.page.get_by_test_id("chat-send").click()
        self.page.get_by_test_id("investigation-result").wait_for(timeout=60_000)
        return self
