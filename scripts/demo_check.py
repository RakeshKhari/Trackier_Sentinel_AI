#!/usr/bin/env python
"""Pre-demo check: verifies, against the RUNNING app, every claim made in the 4-minute demo script and all ten
injected scenarios. Exit code 0 = safe to present.

Usage:  .venv/bin/python scripts/demo_check.py [--base http://127.0.0.1:8000]
Uses one analyst login (the login endpoint is rate limited). Read-mostly: it creates investigation history entries
and one reconciliation run, exactly as the live demo does.
"""
from __future__ import annotations

import argparse
import sys

import httpx

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    c = httpx.Client(base_url=f"{args.base}/api/v1", timeout=90)
    try:
        h = c.get("/health").json()
    except httpx.HTTPError:
        print("Backend not reachable - start it with ./scripts/start.sh")
        return 2
    check("backend healthy", h.get("status") == "ok", f"ai_mode={h.get('ai_mode')}")
    r = c.post("/auth/login", json={"email": "analyst@demo.sentinel", "password": "Analyst@123"})
    if r.status_code != 200:
        print(f"Login failed ({r.status_code}). If 429, wait 60s and retry.")
        return 2
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    # 0:00 Overview & business impact
    ov = c.get("/dashboard/overview").json()
    imp = {i["key"]: i for i in ov.get("impact", {}).get("items", [])}
    check("overview: data is labelled synthetic", ov.get("data_origin") == "synthetic")
    check("overview: impact panel computed", len(imp) >= 6, f"{len(imp)} impact items")
    check("overview: 20 unattributed advertiser-reported conversions", imp.get("unattributed_conversions", {}).get("value") == 20,
          f"value={imp.get('unattributed_conversions', {}).get('value')}")
    check("overview: payout not credited for 19 traceable conversions", imp.get("payout_uncredited", {}).get("value") == 19,
          f"value={imp.get('payout_uncredited', {}).get('value')}")
    check("overview: 13 publisher notifications not delivered", imp.get("publisher_notifications_failed", {}).get("value") == 13,
          f"value={imp.get('publisher_notifications_failed', {}).get('value')}")
    est = imp.get("conversion_shortfall", {})
    check("overview: shortfall labelled estimate and excludes CMP008", est.get("kind") == "estimate" and "Excluded CMP008" in est.get("detail", ""))

    # 0:35 Command Center CMP001
    inv = c.post("/ai/chat", json={"message": "Why are conversions missing for campaign CMP001?"}).json()["investigation"]
    check("chat CMP001 -> missing click ID", inv["issue_category"] == "Missing click ID in advertiser postback")
    check("chat CMP001 -> 18 rejected postbacks", inv["metrics"].get("rejected_by_error", {}).get("missing_click_id") == 18,
          str(inv["metrics"].get("rejected_by_error")))
    check("chat CMP001 -> change point 2026-11-25", any(c_["id"] == "corr:changepoint:ADV001" and c_["data"]["first_rejection"].startswith("2026-11-25")
                                                       for c_ in inv.get("correlations", [])))

    # 1:15 CLK102
    clk = c.post("/attribution/investigate", json={"click_id": "CLK102"}).json()
    first_fail = next((x for x in clk["checks"] if x["status"] == "fail"), {})
    check("CLK102 breaks at step 5 (postback contains click ID)", first_fail.get("key") == "postback_click_id" and first_fail.get("step") == 5)
    top = clk["root_cause"]["probable_causes"][0]
    check("CLK102 leading hypothesis = macro mapping, high confidence", "macro" in top["cause"].lower() and top["confidence"] == "high")
    check("CLK102 has competing hypothesis with contradicting evidence", len(clk["root_cause"]["probable_causes"]) >= 2
          and bool(clk["root_cause"]["probable_causes"][1].get("contradicting_evidence")))

    # 1:50 Postback validator + observed diff
    v = c.post("/postbacks/validate", json={"url": "https://network.example/conversion?click_id={p1}&amount={amount}", "profile_id": 1,
                                            "advertiser_id": "ADV001", "explain": False}).json()["validation"]
    codes = {f["code"] for f in v["findings"]}
    check("validator flags {p1} mapping + missing txn/token", {"SUSPICIOUS_MAPPING", "MISSING_REQUIRED"} <= codes and not v["valid"])
    check("validator diff: CMP001 dropped click_id, added p1", "OBSERVED_PARAM_DROPPED" in codes and
          any(f["code"] == "OBSERVED_NEW_PARAM" and f["parameter"] == "p1" for f in v["findings"]))

    # 2:30 CMP004
    hc = c.get("/campaigns/CMP004/health").json()
    cvr = next((a for a in hc["anomalies"] if a["code"] == "CVR_DECLINE"), None)
    check("CMP004 CVR decline ~62%", cvr is not None and round(-cvr["change_pct"]) == 62, f"{cvr and cvr['change_pct']}")
    ci = c.post("/campaigns/CMP004/investigate").json()
    rc = ci["root_cause"]
    check("CMP004 -> advertiser-side hypothesis at medium confidence", "advertiser-side" in rc["probable_causes"][0]["cause"].lower()
          and rc["confidence"] == "medium")
    check("CMP004 -> zero rejected postbacks in window", any(x["id"] == "corr:rejections:CMP004" and x["data"]["rejected_recent"] == 0
                                                         for x in ci.get("correlations", [])))

    # 3:00 Reconciliation
    rec = c.post("/reconciliation/run", data={"use_sample": "true"}).json()
    s = rec["summary"]
    check("reconciliation buckets sum to discrepancy", sum(b["count"] for b in s["breakdown"]) == s["discrepancy"], f"discrepancy={s['discrepancy']}")
    check("reconciliation finds the duplicate transaction", next(f["count"] for f in s["findings"] if f["key"] == "duplicate_transaction") == 1)

    # 3:35 Traffic
    tr = c.get("/traffic/report", params={"campaign_id": "CMP008"}).json()
    seg = tr["segments"][0]
    check("traffic: PUB007/CMP008 high-risk with 4 signals", seg["publisher_id"] == "PUB007" and seg["classification"] == "High-risk pattern"
          and len(seg["signals"]) == 4)
    tr10 = c.get("/traffic/report", params={"campaign_id": "CMP010", "publisher_id": "PUB009"}).json()
    check("traffic: PUB009 single signal is only 'Unusual'", tr10["segments"][0]["classification"] == "Unusual")

    # All ten injected scenarios (read-only lifecycle endpoint)
    expected = {"CLK102": "MISSING_CLICK_ID", "CLK103": "DUPLICATE_TRANSACTION", "CLK105": "PUBLISHER_POSTBACK_FAILED",
                "CLK106": "REVENUE_MISMATCH", "CLK107": "DELAYED_POSTBACK", "CLK108": "INVALID_TOKEN", "CLK999999": "UNKNOWN_CLICK_ID",
                "CLK109": "CAMPAIGN_MISMATCH"}
    for click, code in expected.items():
        got = [i["code"] for i in c.get(f"/attribution/{click}").json()["issues"]]
        check(f"scenario {click} -> {code}", code in got, ", ".join(got))
    check("scenario CLK101 healthy (no issues)", c.get("/attribution/CLK101").json()["issues"] == [])

    width = max(len(n) for n, _, _ in RESULTS)
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed - " + ("READY TO PRESENT" if not failed else "NOT READY: reseed with scripts/seed.py and retry"))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
