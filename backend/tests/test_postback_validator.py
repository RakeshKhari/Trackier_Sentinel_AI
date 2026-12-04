from app.services.postback_validator import validate_postback


def codes(r):
    return {f.code for f in r.findings}


def test_spec_example_invalid_mapping(repo):
    r = validate_postback("https://network.example/conversion?click_id={p1}&amount={amount}", repo.profile(1))
    assert not r.valid
    assert "SUSPICIOUS_MAPPING" in codes(r)
    assert set(r.missing_required) == {"transaction_id", "security_token"}
    assert r.suggested_url and "click_id={click_id}" in r.suggested_url and "<SECURE_TOKEN>" in r.suggested_url


def test_valid_url_with_token_is_masked(repo):
    url = "https://network.example/conversion?click_id={click_id}&txn_id={txn_id}&amount={amount}&security_token=abcd1234secretvalue99"
    r = validate_postback(url, repo.profile(1))
    assert r.valid and r.score >= 90
    assert "abcd1234secretvalue99" not in r.url_masked
    assert "abcd1234secretvalue99" not in r.model_dump_json()
    tok = next(p for p in r.parameters if p.name == "security_token")
    assert tok.is_secret and tok.value_masked == "ab****99"


def test_malformed_urls():
    assert "BAD_SCHEME" in codes(validate_postback("ftp://x.example/p?a=1", None))
    assert "WHITESPACE" in codes(validate_postback("https://x.example/p?a=1 2", None))
    assert "BAD_PERCENT_ENCODING" in codes(validate_postback("https://x.example/p?a=%zz", None))
    assert "NO_PARAMETERS" in codes(validate_postback("https://x.example/p", None))
    assert "EMPTY_URL" in codes(validate_postback("   ", None))
    assert "UNBALANCED_MACRO" in codes(validate_postback("https://x.example/p?click_id={click_id&a=1", None))


def test_http_warning_and_duplicate_params(repo):
    r = validate_postback("http://n.example/c?click_id={click_id}&click_id={click_id}&txn_id={txn_id}&amount={amount}&security_token=zzzzzzzz", repo.profile(1))
    assert {"INSECURE_SCHEME", "DUPLICATE_PARAMETER"} <= codes(r)


def test_wrong_parameter_name(repo):
    r = validate_postback("https://n.example/c?cid={click_id}&txn_id={txn_id}&amount={amount}&security_token=zzzzzzzz", repo.profile(1))
    assert "WRONG_PARAMETER_NAME" in codes(r)
    assert "click_id" in r.missing_required


def test_bracket_profile_and_foreign_syntax(repo):
    prof = repo.profile(2)
    ok = validate_postback("https://n.example/c?clickid=[CLICK_ID]&order_id=[ORDER_ID]&auth=secretsecret", prof)
    assert ok.valid
    bad = validate_postback("https://n.example/c?clickid={click_id}&order_id=[ORDER_ID]&auth=secretsecret", prof)
    assert "FOREIGN_MACRO_SYNTAX" in codes(bad)


def test_hardcoded_amount_and_no_profile_heuristics():
    r = validate_postback("https://n.example/c?amount=10.00", None)
    assert {"HARDCODED_AMOUNT", "NO_CLICK_ID", "NO_TRANSACTION_ID", "NO_SECURITY_TOKEN"} <= codes(r)


def test_publisher_profile(repo):
    r = validate_postback("https://pub.example/pb?click_id={sub1}&payout={payout}", repo.profile(3))
    assert r.valid
