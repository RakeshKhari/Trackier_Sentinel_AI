"""Shared automation fixtures: API client, logged-in browser page, failure artifacts (screenshots, console logs, API metadata)."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from utilities.api_client import ApiClient
from utilities.config import ARTIFACTS_DIR, BASE_URL, QA_PASSWORD, QA_USER

try:
    import allure  # type: ignore
except Exception:  # noqa: BLE001
    allure = None

ART = Path(ARTIFACTS_DIR)


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    setattr(item, f"rep_{rep.when}", rep)


@pytest.fixture(scope="session")
def _api_token():
    return ApiClient().login().token  # one login per session (login endpoint is rate-limited)


@pytest.fixture()
def api(request, _api_token):
    client = ApiClient()
    client.token = _api_token
    yield client
    if allure:
        allure.attach(json.dumps(client.calls, indent=2), "api_calls.json", allure.attachment_type.JSON)
    rep = getattr(request.node, "rep_call", None)
    if rep is not None and rep.failed:
        (ART / "api").mkdir(parents=True, exist_ok=True)
        (ART / "api" / f"{_safe(request.node.name)}.json").write_text(json.dumps(client.calls, indent=2))


@pytest.fixture(scope="session")
def _ui_storage_state(browser):
    """Log in through the real login form once per session and reuse the authenticated storage state."""
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(f"{BASE_URL}/login")
    page.get_by_test_id("login-email").fill(QA_USER)
    page.get_by_test_id("login-password").fill(QA_PASSWORD)
    page.get_by_test_id("login-submit").click()
    page.get_by_test_id("kpi-grid").wait_for(timeout=30_000)
    state = ctx.storage_state()
    ctx.close()
    return state


@pytest.fixture()
def app_page(browser, request, _ui_storage_state):
    """Logged-in page against the local demo frontend. Captures console logs + screenshot on failure."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, storage_state=_ui_storage_state)
    page = ctx.new_page()
    page.set_default_timeout(20_000)
    logs: list[str] = []
    page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}"))
    page.on("pageerror", lambda e: logs.append(f"[pageerror] {e}"))
    page.goto(f"{BASE_URL}/")
    page.get_by_test_id("kpi-grid").wait_for(timeout=30_000)
    yield page
    rep = getattr(request.node, "rep_call", None)
    name = _safe(request.node.name)
    if rep is not None and rep.failed:
        (ART / "screenshots").mkdir(parents=True, exist_ok=True)
        (ART / "browser_logs").mkdir(parents=True, exist_ok=True)
        shot = ART / "screenshots" / f"{name}.png"
        page.screenshot(path=str(shot), full_page=True)
        (ART / "browser_logs" / f"{name}.console.txt").write_text("\n".join(logs) or "(no console output)")
        if allure:
            allure.attach.file(str(shot), "failure_screenshot", allure.attachment_type.PNG)
            allure.attach("\n".join(logs), "browser_console", allure.attachment_type.TEXT)
    ctx.close()


def pytest_configure(config):
    os.makedirs(ARTIFACTS_DIR, exist_ok=True)
