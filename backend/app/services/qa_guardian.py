"""QA Release Guardian - runs PREDEFINED test suites against the local demo app (or an explicitly
authorized staging URL), captures results/artifacts and triages failures.

Security: only allow-listed suite keys can be executed; no user-provided paths, code or arguments
reach the subprocess. Generated code is never executed. Application code/config is never modified.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select

from app.agents.prompts import QA_SYSTEM
from app.core.config import PROJECT_ROOT, get_settings
from app.core.masking import sanitize_text
from app.database.session import SessionLocal
from app.models.entities import TestExecution, utcnow
from app.services.claude_service import ClaudeUnavailable, get_claude_service

log = logging.getLogger("sentinel.qa")

AUTOMATION_DIR = PROJECT_ROOT / "automation"
ARTIFACTS_DIR = PROJECT_ROOT / "automation" / "artifacts"

SUITES: dict[str, dict] = {
    "api_workflows": {"name": "API workflow tests", "path": "tests/api", "kind": "api",
                      "description": "Login, campaigns, attribution, postback validation, reconciliation and health via the REST API (local demo app)."},
    "ui_journeys": {"name": "UI end-to-end journeys (Playwright)", "path": "tests/e2e", "kind": "ui",
                    "description": "Journeys 1-5: Attribution Detective, Postback Validator, Campaign Health, Reconciliation, AI Command Center."},
    "trackier_workflows_staging": {"name": "Tracking platform workflows (authorized staging only)", "path": "tests/staging", "kind": "api",
                                   "description": "Template tests for login, campaign creation, publisher assignment, tracking links, click & postback flows. "
                                                  "Skipped unless QA_STAGING_BASE_URL points to an explicitly authorized staging environment."},
    "failure_triage_demo": {"name": "Failure triage demo (synthetic failures)", "path": "tests/demo_failures", "kind": "api",
                            "description": "Deliberately failing tests that exercise each failure classification. Clearly synthetic."},
}

Classification = Literal["application_defect", "configuration_issue", "environment_issue", "network_issue", "test_data_issue",
                         "automation_issue", "unknown"]

RULES: list[tuple[str, re.Pattern]] = [
    ("network_issue", re.compile(r"ECONNREFUSED|Connection refused|ConnectError|ERR_CONNECTION_REFUSED|Max retries exceeded|Name or service not known|nodename nor servname|ConnectTimeout|ReadTimeout|NETWORK_ISSUE", re.I)),
    ("environment_issue", re.compile(r"Executable doesn't exist|playwright install|browserType\.launch|ModuleNotFoundError|Address already in use|No space left|ENVIRONMENT_ISSUE", re.I)),
    ("configuration_issue", re.compile(r"\b401\b|\b403\b|Unauthorized|Forbidden|invalid (api )?token|missing environment variable|CONFIGURATION_ISSUE", re.I)),
    ("automation_issue", re.compile(r"strict mode violation|waiting for (locator|selector)|Locator\.|locator resolved to|selector .* not found|AUTOMATION_ISSUE", re.I)),
    ("test_data_issue", re.compile(r"test data|fixture .* not found|KeyError|TEST_DATA_ISSUE|not present in seed", re.I)),
    ("application_defect", re.compile(r"AssertionError|assert |Internal Server Error|\b500\b|APPLICATION_DEFECT", re.I)),
]

_run_lock = threading.Lock()
_active_run: str | None = None


class QAExplanation(BaseModel):
    summary: str
    classification: Classification
    likely_cause: str
    next_steps: list[str]
    source: Literal["demo", "claude"] = "demo"


def classify_failure(text: str) -> Classification:
    for label, rx in RULES:
        if rx.search(text or ""):
            return label  # type: ignore[return-value]
    return "unknown"


TEMPLATES = {
    "application_defect": ("The application returned a result that differs from the expected behaviour.", ["Reproduce manually with the same input.", "Compare the API response with the expected contract.", "Raise a defect with the captured request/response metadata."]),
    "configuration_issue": ("Authentication or configuration rejected the request (e.g. credentials, roles, tokens).", ["Verify the QA credentials/role.", "Check environment variables for the target environment."]),
    "environment_issue": ("The test environment is missing a dependency or could not start a component.", ["Run `playwright install chromium`.", "Verify the Python/Node environment."]),
    "network_issue": ("The target service could not be reached.", ["Confirm the backend/frontend are running on the configured URLs.", "Check firewall/VPN and DNS."]),
    "test_data_issue": ("The test relied on data that does not exist in the target dataset.", ["Re-seed the demo database (`python scripts/seed.py`).", "Update the test data reference."]),
    "automation_issue": ("The automation could not locate or interact with a UI element (selector/timing).", ["Check the approved selector (data-testid) still exists.", "Inspect the screenshot captured at failure."]),
    "unknown": ("The failure does not match a known pattern.", ["Inspect the stack trace and logs."]),
}


def explain_failure(test_name: str, error: str, trace: str, classification: Classification) -> QAExplanation:
    claude = get_claude_service()
    if claude.enabled:
        class _Out(BaseModel):
            summary: str
            classification: Classification
            likely_cause: str
            next_steps: list[str]
        try:
            res = claude.structured(system=QA_SYSTEM, purpose="qa_failure", schema=_Out, max_tokens=3000,
                                    user=f"<test_failure>\nname: {sanitize_text(test_name, 300)}\npre_classification: {classification}\n"
                                         f"error: {sanitize_text(error, 1500)}\ntrace:\n{sanitize_text(trace[-3000:], 3000)}\n</test_failure>")
            o = res.output
            return QAExplanation(summary=o.summary, classification=o.classification, likely_cause=o.likely_cause, next_steps=o.next_steps[:5], source="claude")
        except ClaudeUnavailable as exc:
            log.warning("QA explanation fell back to demo: %s", exc)
    cause, steps = TEMPLATES[classification]
    first = (error or "").strip().splitlines()[0][:240] if error else "No error message captured."
    return QAExplanation(summary=f"{test_name} failed: {first}", classification=classification, likely_cause=cause, next_steps=steps)


def parse_junit(xml_path: Path) -> list[dict]:
    if not xml_path.exists():
        return []
    root = ET.parse(xml_path).getroot()
    out = []
    for tc in root.iter("testcase"):
        name = f"{tc.get('classname', '')}::{tc.get('name', '')}"
        duration = int(float(tc.get("time", "0")) * 1000)
        status, msg, trace = "passed", None, None
        for tag in ("failure", "error"):
            el = tc.find(tag)
            if el is not None:
                status = "failed" if tag == "failure" else "error"
                msg, trace = el.get("message", ""), el.text or ""
        if tc.find("skipped") is not None:
            status, msg = "skipped", tc.find("skipped").get("message", "")
        out.append({"name": name, "duration_ms": duration, "status": status, "message": msg, "trace": trace})
    return out


def start_run(tenant_id: int, suite: str, triggered_by: str) -> str:
    global _active_run
    if suite not in SUITES:
        raise KeyError(suite)
    with _run_lock:
        if _active_run:
            raise RuntimeError("A QA run is already in progress.")
        run_id = uuid.uuid4().hex
        _active_run = run_id
    db = SessionLocal()
    try:
        db.add(TestExecution(tenant_id=tenant_id, run_id=run_id, suite=suite, test_name="(suite run)", status="running",
                             artifacts={"triggered_by": triggered_by}, started_at=utcnow()))
        db.commit()
    finally:
        db.close()
    threading.Thread(target=_execute, args=(tenant_id, suite, run_id), daemon=True).start()
    return run_id


def _execute(tenant_id: int, suite: str, run_id: str) -> None:
    global _active_run
    settings = get_settings()
    run_dir = ARTIFACTS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    junit = run_dir / "junit.xml"
    allure_results = run_dir / "allure-results"
    cmd = [sys.executable, "-m", "pytest", str(AUTOMATION_DIR / SUITES[suite]["path"]), "-q", "-p", "no:cacheprovider",
           f"--junitxml={junit}", f"--alluredir={allure_results}", "--rootdir", str(AUTOMATION_DIR)]
    env = {**os.environ, "QA_BASE_URL": settings.qa_base_url, "QA_API_BASE_URL": settings.qa_api_base_url,
           "QA_ARTIFACTS_DIR": str(run_dir), "PYTHONPATH": str(AUTOMATION_DIR)}
    env.pop("ANTHROPIC_API_KEY", None)  # tests never need the LLM key
    if settings.qa_staging_base_url:
        env["QA_STAGING_BASE_URL"] = settings.qa_staging_base_url
    started = datetime.now()
    stdout = ""
    try:
        proc = subprocess.run(cmd, cwd=str(AUTOMATION_DIR), env=env, capture_output=True, text=True, timeout=settings.qa_run_timeout_seconds)
        stdout = (proc.stdout or "")[-20000:] + (proc.stderr or "")[-5000:]
    except subprocess.TimeoutExpired:
        stdout = "QA run timed out."
    except Exception as exc:  # noqa: BLE001 - record any runner failure
        stdout = f"Runner error: {type(exc).__name__}"
    (run_dir / "pytest_output.txt").write_text(stdout)
    report_url = None
    if shutil.which("allure") and allure_results.exists():
        try:
            subprocess.run(["allure", "generate", str(allure_results), "-o", str(run_dir / "allure-report"), "--clean"],
                           capture_output=True, timeout=120)
            if (run_dir / "allure-report" / "index.html").exists():
                report_url = f"/qa-reports/{run_id}/index.html"
        except Exception:  # noqa: BLE001
            log.warning("allure report generation failed")
    cases = parse_junit(junit)
    db = SessionLocal()
    try:
        header = db.scalar(select(TestExecution).where(TestExecution.run_id == run_id, TestExecution.test_name == "(suite run)"))
        for c in cases:
            classification, explanation = None, None
            if c["status"] in ("failed", "error"):
                classification = classify_failure(f"{c['message']}\n{c['trace']}")
                explanation = explain_failure(c["name"], c["message"] or "", c["trace"] or "", classification).model_dump()
                classification = explanation["classification"]
            shot_name = re.sub(r"[^A-Za-z0-9_.-]", "_", c["name"].split("::")[-1]) + ".png"
            artifacts = {}
            if (run_dir / "screenshots" / shot_name).exists():
                artifacts["screenshot"] = f"/api/v1/qa/artifacts/{run_id}/screenshots/{shot_name}"
            log_name = shot_name.replace(".png", ".console.txt")
            if (run_dir / "browser_logs" / log_name).exists():
                artifacts["browser_log"] = f"/api/v1/qa/artifacts/{run_id}/browser_logs/{log_name}"
            db.add(TestExecution(tenant_id=tenant_id, run_id=run_id, suite=suite, test_name=c["name"][:300], status=c["status"],
                                 duration_ms=c["duration_ms"], classification=classification, error_message=(c["message"] or "")[:4000] or None,
                                 stack_trace=(c["trace"] or "")[-8000:] or None, explanation=explanation, artifacts=artifacts,
                                 started_at=header.started_at if header else utcnow(), finished_at=utcnow()))
        if header:
            passed = sum(c["status"] == "passed" for c in cases)
            failed = sum(c["status"] in ("failed", "error") for c in cases)
            header.status = "error" if not cases else ("failed" if failed else "passed")
            header.duration_ms = int((datetime.now() - started).total_seconds() * 1000)
            header.finished_at = utcnow()
            header.artifacts = {**(header.artifacts or {}), "passed": passed, "failed": failed, "skipped": sum(c["status"] == "skipped" for c in cases),
                                "total": len(cases), "allure_report": report_url, "output_tail": stdout[-3000:]}
            if not cases:
                header.error_message = "No test results were produced. See runner output."
        db.commit()
    finally:
        db.close()
        with _run_lock:
            _active_run = None


def active_run() -> str | None:
    return _active_run
