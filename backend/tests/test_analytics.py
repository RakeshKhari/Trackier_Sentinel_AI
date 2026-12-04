"""Campaign health + traffic anomaly analytics."""
from decimal import Decimal

from app.analytics.campaign_health import evaluate_all
from app.analytics.traffic import analyze_traffic


def by_id(items):
    return {h.campaign_id: h for h in items}


def test_cvr_calculation_matches_raw_metrics(repo, thresholds):
    h = by_id(evaluate_all(repo, thresholds))["CMP002"]
    rows = repo.metrics(repo.campaign_by_ext("CMP002").id)
    clicks, conv = sum(r.clicks for r in rows), sum(r.conversions for r in rows)
    assert h.totals["clicks"] == clicks and h.totals["conversions"] == conv
    assert h.totals["cvr_pct"] == round(conv / clicks * 100, 2)
    rev = sum((Decimal(r.revenue) for r in rows), Decimal(0))
    assert h.totals["revenue"] == f"{rev:.2f}"  # Decimal arithmetic, no float drift


def test_scenario4_cvr_decline_detected(repo, thresholds):
    h = by_id(evaluate_all(repo, thresholds))["CMP004"]
    codes = [a.code for a in h.anomalies]
    assert "CVR_DECLINE" in codes
    assert h.status == "critical"
    cvr = next(a for a in h.anomalies if a.code == "CVR_DECLINE")
    assert cvr.first_observed is not None
    assert any("stable" in e for e in cvr.explanations)  # clicks stable -> not a traffic problem


def test_only_injected_campaigns_flagged(repo, thresholds):
    hs = by_id(evaluate_all(repo, thresholds))
    for clean in ("CMP005", "CMP006", "CMP007", "CMP009", "CMP010"):
        assert hs[clean].anomalies == [], (clean, [a.code for a in hs[clean].anomalies])
    assert any(a.code == "ADV_POSTBACK_FAILURE_PCT" for a in hs["CMP001"].anomalies)


def test_thresholds_are_configurable(repo, thresholds):
    strict = thresholds.model_copy(update={"cvr_drop_threshold_pct": 99})
    assert not any(a.code == "CVR_DECLINE" for a in by_id(evaluate_all(repo, strict))["CMP004"].anomalies)


def test_epc_requires_volume(repo, thresholds):
    h = by_id(evaluate_all(repo, thresholds))["CMP001"]
    assert h.totals["epc"] is not None  # >100 clicks


def test_scenario10_traffic_high_risk(repo, thresholds):
    r = analyze_traffic(repo, thresholds)
    top = r.segments[0]
    assert (top.publisher_id, top.campaign_id, top.classification) == ("PUB007", "CMP008", "High-risk pattern")
    assert {s.code for s in top.signals} >= {"CLICK_SPIKE", "IP_CONCENTRATION", "UA_ANOMALY"}
    assert all(s.detail for s in top.signals)  # every classification has evidence


def test_single_signal_is_only_unusual(repo, thresholds):
    r = analyze_traffic(repo, thresholds, campaign_ext="CMP010", publisher_ext="PUB009")
    seg = r.segments[0]
    assert seg.classification == "Unusual"
    assert [s.code for s in seg.signals] == ["FAST_CTIT"]
    assert "Not sufficient on its own" in seg.explanation


def test_traffic_filters_and_unknown_entity(repo, thresholds):
    r = analyze_traffic(repo, thresholds, campaign_ext="CMP002")
    assert {s.campaign_id for s in r.segments} == {"CMP002"}
    import pytest

    with pytest.raises(LookupError):
        analyze_traffic(repo, thresholds, campaign_ext="CMP777")
