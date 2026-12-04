from pathlib import Path

import pytest

from app.services.qa_guardian import classify_failure, explain_failure, parse_junit


@pytest.mark.parametrize("text,expected", [
    ("httpx.ConnectError: [Errno 61] Connection refused", "network_issue"),
    ("BrowserType.launch: Executable doesn't exist at /x", "environment_issue"),
    ("AssertionError: expected 401 Unauthorized to be 200", "configuration_issue"),
    ("TimeoutError: waiting for locator('[data-testid=x]')", "automation_issue"),
    ("KeyError: 'CLK555' not present in seed", "test_data_issue"),
    ("AssertionError: assert 'Healthy' == 'Missing click ID'", "application_defect"),
    ("something odd happened", "unknown"),
])
def test_classification_rules(text, expected):
    assert classify_failure(text) == expected


def test_demo_explanation():
    e = explain_failure("t::x", "Connection refused", "trace", "network_issue")
    assert e.source == "demo" and e.classification == "network_issue" and e.next_steps


def test_parse_junit(tmp_path: Path):
    p = tmp_path / "j.xml"
    p.write_text("""<testsuites><testsuite><testcase classname="a" name="ok" time="0.1"/>
    <testcase classname="a" name="bad" time="0.2"><failure message="AssertionError: x">trace</failure></testcase>
    <testcase classname="a" name="skip" time="0"><skipped message="no staging"/></testcase></testsuite></testsuites>""")
    rows = parse_junit(p)
    assert [r["status"] for r in rows] == ["passed", "failed", "skipped"]
    assert rows[1]["duration_ms"] == 200


def test_qa_endpoints(client, analyst, viewer):
    suites = client.get("/api/v1/qa/suites", headers=viewer).json()
    assert {s["key"] for s in suites} == {"api_workflows", "ui_journeys", "trackier_workflows_staging", "failure_triage_demo"}
    assert client.post("/api/v1/qa/run", headers=analyst, json={"suite": "../../etc"}).status_code == 422
    assert client.post("/api/v1/qa/run", headers=viewer, json={"suite": "api_workflows"}).status_code == 403
    assert client.get("/api/v1/qa/artifacts/" + "a" * 32 + "/screenshots/../../x", headers=viewer).status_code == 404
