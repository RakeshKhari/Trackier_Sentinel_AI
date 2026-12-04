import pytest

from app.services.reconciliation import CSVValidationError, build_sample_datasets, parse_csv, reconcile, rows_from_dicts


@pytest.fixture()
def sample_result(db, repo, thresholds):
    adv, plat = build_sample_datasets(db, 1)
    return reconcile(rows_from_dicts(adv, "advertiser"), rows_from_dicts(plat, "platform"), repo, thresholds)


def bucket(res, key, kind="breakdown"):
    return next(b["count"] for b in res.summary[kind] if b["key"] == key)


def txns(res, cat):
    return {i.transaction_id for i in res.items if i.category == cat}


def test_breakdown_sums_to_discrepancy(sample_result):
    s = sample_result.summary
    assert sum(b["count"] for b in s["breakdown"]) == s["discrepancy"]
    assert s["discrepancy"] == s["advertiser_unique_transactions"] - s["matched_approved"]


def test_injected_reconciliation_findings(sample_result):
    assert "TXN-ADV001-90102" in txns(sample_result, "missing_click_id")
    assert "TXN-ADV004-90199" in txns(sample_result, "unmatched_click_id")
    assert "TXN-ADV003-90108" in txns(sample_result, "postback_rejected_auth")
    assert txns(sample_result, "duplicate_transaction") == {"TXN-ADV002-DUP-7781"}
    assert "TXN-ADV004-90106" in txns(sample_result, "revenue_mismatch")
    assert "TXN-ADV003-90109" in txns(sample_result, "campaign_mismatch")
    assert "TXN-ADV005-90107" in txns(sample_result, "delayed")
    assert bucket(sample_result, "unmatched_transaction") == 4
    assert bucket(sample_result, "unknown") == 2
    assert bucket(sample_result, "payout_mismatch", "findings") == 2
    assert bucket(sample_result, "publisher_mismatch", "findings") == 2


def test_csv_validation_errors():
    with pytest.raises(CSVValidationError, match="Missing required column"):
        parse_csv(b"foo,bar\n1,2\n", "advertiser", 100)
    with pytest.raises(CSVValidationError) as e:
        parse_csv(b"transaction_id,revenue,status\nT1,abc,approved\nT2,5,maybe\n", "advertiser", 100)
    assert any("not a valid decimal" in x for x in e.value.errors)
    assert any("status" in x for x in e.value.errors)
    with pytest.raises(CSVValidationError, match="UTF-8"):
        parse_csv(b"\xff\xfe\x00\x01", "advertiser", 100)
    with pytest.raises(CSVValidationError, match="Too many rows"):
        parse_csv(b"transaction_id,revenue\n" + b"".join(f"T{i},1\n".encode() for i in range(6)), "advertiser", 5)
    with pytest.raises(CSVValidationError, match="no data rows"):
        parse_csv(b"transaction_id,revenue\n", "advertiser", 5)


def test_decimal_precision(repo, thresholds):
    adv = parse_csv(b"transaction_id,revenue\nT1,0.30\n", "advertiser", 10)
    plat = parse_csv(b"transaction_id,revenue,status\nT1,0.30,approved\n", "platform", 10)
    res = reconcile(adv, plat, repo, thresholds)
    assert res.summary["discrepancy"] == 0 and not res.items


def test_upload_endpoint(client, analyst):
    adv = b"transaction_id,click_id,revenue,status\nT-1,CLK101,40.00,approved\nT-2,,10.00,approved\n"
    plat = b"transaction_id,status,revenue,conversion_id\nT-1,approved,35.00,C1\nT-3,approved,5.00,C3\n"
    r = client.post("/api/v1/reconciliation/run", headers=analyst,
                    files={"advertiser_file": ("adv.csv", adv, "text/csv"), "platform_file": ("plat.csv", plat, "text/csv")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["summary"]["discrepancy"] == 1
    cats = {i["category"] for i in d["items"]}
    assert {"revenue_mismatch", "platform_only", "unknown"} <= cats
    rep = client.get(f"/api/v1/reconciliation/{d['id']}/report.csv", headers=analyst)
    assert rep.status_code == 200 and "revenue_mismatch" in rep.text


def test_upload_rejects_bad_files(client, analyst):
    r = client.post("/api/v1/reconciliation/run", headers=analyst,
                    files={"advertiser_file": ("adv.exe", b"MZ", "application/octet-stream"), "platform_file": ("p.csv", b"a", "text/csv")})
    assert r.status_code == 415
    big = b"transaction_id,revenue\n" + b"x" * (2 * 1024 * 1024 + 10)
    r = client.post("/api/v1/reconciliation/run", headers=analyst,
                    files={"advertiser_file": ("a.csv", big, "text/csv"), "platform_file": ("p.csv", b"transaction_id,status,revenue\nT,approved,1\n", "text/csv")})
    assert r.status_code == 413
    r = client.post("/api/v1/reconciliation/run", headers=analyst,
                    files={"advertiser_file": ("a.csv", b"bad,header\n1,2\n", "text/csv"), "platform_file": ("p.csv", b"transaction_id,status,revenue\nT,approved,1\n", "text/csv")})
    assert r.status_code == 422 and "errors" in r.json()["detail"]


def test_report_escapes_formula_injection(client, analyst):
    adv = b"transaction_id,revenue\n=HYPERLINK(\"x\"),1\n"
    plat = b"transaction_id,status,revenue\nOTHER,approved,1\n"
    d = client.post("/api/v1/reconciliation/run", headers=analyst,
                    files={"advertiser_file": ("a.csv", adv, "text/csv"), "platform_file": ("p.csv", plat, "text/csv")}).json()
    rep = client.get(f"/api/v1/reconciliation/{d['id']}/report.csv", headers=analyst).text
    assert "'=HYPERLINK" in rep


def test_sample_run_and_download(client, analyst):
    r = client.post("/api/v1/reconciliation/run", headers=analyst, data={"use_sample": "true"})
    assert r.status_code == 200
    assert r.json()["investigation"]["intent"] == "CONVERSION_RECONCILIATION"
    s = client.get("/api/v1/reconciliation/samples/advertiser", headers=analyst)
    assert s.status_code == 200 and s.text.startswith("transaction_id")


def test_sample_datasets_for_tenant_without_conversions(db, client, tenant_b):
    # regression: tenant B (5 clicks, 0 conversions) used to raise ValueError -> HTTP 500
    assert build_sample_datasets(db, 2) == ([], [])
    assert client.get("/api/v1/reconciliation/samples/advertiser", headers=tenant_b).status_code == 404
    assert client.post("/api/v1/reconciliation/run", headers=tenant_b, data={"use_sample": "true"}).status_code == 422
    r = client.post("/api/v1/ai/chat", headers=tenant_b, json={"message": "Compare advertiser and platform conversions"})
    assert r.status_code == 200 and "No conversion data" in r.json()["investigation"]["summary"]
