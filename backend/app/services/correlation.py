"""Deterministic correlation engine.

Turns isolated findings into cross-record evidence *before* any explanation is generated:
change points, blast radius, peer comparisons, outlier tests and timing alignment. Each correlation
states which issue codes it supports or contradicts. The evidence-strength score derived from these
correlations sets a ceiling on the confidence any explanation (Claude or demo) may claim.

Everything here is computed in Python from tenant-scoped repository data; the LLM never computes it.
"""
from __future__ import annotations

import statistics
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qsl

from app.core.tenant_settings import TenantThresholds
from app.repositories.tracking import TrackingRepository
from app.schemas.investigation import Correlation, InvestigationResult

STRENGTH_POINTS = {"strong": 2.0, "moderate": 1.0, "weak": 0.5}


def _params(raw: str) -> dict[str, str]:
    return dict(parse_qsl(raw or "", keep_blank_values=True))


def _fmt(t: datetime | None) -> str:
    return f"{t:%Y-%m-%d %H:%M} UTC" if t else "n/a"


class CorrelationEngine:
    def __init__(self, repo: TrackingRepository, t: TenantThresholds):
        self.repo, self.t = repo, t

    # ------------------------------------------------------------------ entry point
    def correlate(self, r: InvestigationResult) -> list[Correlation]:
        codes = {i.code for i in r.issues}
        ent = r.entities
        adv = self.repo.advertiser_by_ext(ent.advertiser_id) if ent.advertiser_id else None
        camp = self.repo.campaign_by_ext(ent.campaign_id) if ent.campaign_id else None
        if adv is None and camp is not None:
            adv = self.repo.advertisers.get(camp.advertiser_id)
        pub = self.repo.publisher_by_ext(ent.publisher_id) if ent.publisher_id else None
        out: list[Correlation] = []
        if "MISSING_CLICK_ID" in codes and adv:
            out += self.missing_click_id(adv.id)
        if "INVALID_TOKEN" in codes and adv:
            out += self.token_pattern(adv.id)
        if "PUBLISHER_POSTBACK_FAILED" in codes:
            failing = [pub.id] if pub else self._failing_publishers()
            for pid in failing[:3]:
                out += self.publisher_delivery(pid)
        if "DUPLICATE_TRANSACTION" in codes and ent.transaction_id:
            out += self.duplicate_pattern(ent.transaction_id)
        if "REVENUE_MISMATCH" in codes and camp:
            out += self.revenue_pattern(camp.id)
        if "DELAYED_POSTBACK" in codes and adv:
            out += self.delay_pattern(adv.id, ent.click_id)
        if "CAMPAIGN_MISMATCH" in codes and adv:
            out += self.campaign_mapping_pattern(adv.id)
        if "UNKNOWN_CLICK_ID" in codes:
            out += self.unknown_click_pattern(ent.click_id)
        if "CVR_DECLINE" in codes and camp:
            out += self.cvr_decline_pattern(camp.id)
        # de-duplicate by id, keep order
        seen: set[str] = set()
        return [c for c in out if not (c.id in seen or seen.add(c.id))]

    def _failing_publishers(self) -> list[int]:
        cnt = Counter(p.publisher_id for p in self.repo.publisher_postbacks(status="failed"))
        return [pid for pid, _ in cnt.most_common()]

    # ------------------------------------------------------------------ missing click id
    def missing_click_id(self, adv_id: int) -> list[Correlation]:
        a = self.repo.adv_ext(adv_id)
        pbs = self.repo.postbacks(advertiser_id=adv_id)
        rej = [p for p in pbs if p.error_code == "missing_click_id"]
        if not rej:
            return []
        first, last = rej[0].received_at, rej[-1].received_at
        ok_before = [p for p in pbs if p.processing_status == "accepted" and p.click_id and p.received_at < first]
        rej_campaigns = sorted({p.campaign_ref for p in rej if p.campaign_ref})
        # change point is campaign-scoped when other campaigns of the advertiser keep working
        ok_after_same = [p for p in pbs if p.processing_status == "accepted" and p.click_id and p.received_at >= first and p.campaign_ref in rej_campaigns]
        ok_after_other = [p for p in pbs if p.processing_status == "accepted" and p.click_id and p.received_at >= first and p.campaign_ref not in rej_campaigns]
        before_keys = Counter(k for p in ok_before if p.campaign_ref in rej_campaigns for k in _params(p.raw_query))
        after_keys = Counter(k for p in rej for k in _params(p.raw_query))
        added = sorted(k for k in after_keys if k not in before_keys)
        removed = sorted(k for k in before_keys if k not in after_keys)
        out: list[Correlation] = []
        complete = not ok_after_same and len(rej) >= 3
        out.append(Correlation(
            id=f"corr:changepoint:{a}",
            title="Integration change point",
            statement=(f"{a} postbacks for {', '.join(rej_campaigns)} carried click_id until {_fmt(ok_before[-1].received_at) if ok_before else 'n/a'} "
                       f"({len([p for p in ok_before if p.campaign_ref in rej_campaigns])} accepted). From {_fmt(first)} to {_fmt(last)}, "
                       f"{len(rej)} postbacks arrived without click_id and {len(ok_after_same)} arrived with it. "
                       f"Parameters added: {', '.join(added) or 'none'}; removed: {', '.join(removed) or 'none'}."),
            strength="strong" if complete else "moderate" if len(rej) >= 2 else "weak",
            supports=["MISSING_CLICK_ID"],
            data={"first_rejection": first.isoformat(), "last_rejection": last.isoformat(), "rejected": len(rej),
                  "accepted_with_click_id_after": len(ok_after_same), "params_added": added, "params_removed": removed},
        ))
        # do the substituted values really match recorded clicks? -> value is the click id, just in the wrong parameter
        vals = [v for p in rej for k, v in _params(p.raw_query).items() if k in added]
        matched = self.repo.click_exists_many(set(vals)) if vals else set()
        if vals:
            share = len(matched) / len(set(vals))
            out.append(Correlation(
                id=f"corr:rawvalue:{a}",
                title="Substituted parameter carries real click IDs",
                statement=f"{len(matched)} of {len(set(vals))} values in the new parameter(s) {', '.join(added)} match recorded click IDs.",
                strength="strong" if share >= 0.9 else "moderate" if share >= 0.5 else "weak",
                supports=["MISSING_CLICK_ID"], data={"matched": len(matched), "distinct_values": len(set(vals))},
            ))
        all_camps = sorted(c.external_id for c in self.repo.campaigns.values() if c.advertiser_id == adv_id)
        scope = "campaign-specific" if ok_after_other else "advertiser-wide"
        out.append(Correlation(
            id=f"corr:blastradius:{a}",
            title="Blast radius",
            statement=(f"Affected campaigns: {', '.join(rej_campaigns)} of {a}'s {', '.join(all_camps)}. "
                       + (f"{len(ok_after_other)} postbacks for other {a} campaigns kept arriving with click_id, so the change is {scope} (a per-offer postback template)."
                          if ok_after_other else f"No {a} campaign received a valid postback after the change, so the change is {scope}.")),
            strength="moderate", supports=["MISSING_CLICK_ID"], data={"scope": scope, "affected": rej_campaigns, "advertiser_campaigns": all_camps},
        ))
        for ext in rej_campaigns[:2]:
            c = self.repo.campaign_by_ext(ext)
            if c:
                out += self._conversion_shift(c.id, first, "MISSING_CLICK_ID")
        return out

    def _conversion_shift(self, campaign_id: int, at: datetime, supports: str) -> list[Correlation]:
        rows = self.repo.metrics(campaign_id)
        before = [m for m in rows if at.date() - timedelta(days=14) <= m.day < at.date()]
        after = [m for m in rows if m.day >= at.date()]
        if not before or not after:
            return []
        cb, ca = sum(m.clicks for m in before) / len(before), sum(m.clicks for m in after) / len(after)
        vb, va = sum(m.conversions for m in before) / len(before), sum(m.conversions for m in after) / len(after)
        ext = self.repo.camp_ext(campaign_id)
        drop = (vb - va) / vb * 100 if vb else 0
        click_change = (ca - cb) / cb * 100 if cb else 0
        return [Correlation(
            id=f"corr:convshift:{ext}",
            title="Timing alignment with conversion drop",
            statement=(f"{ext} attributed conversions fell from {vb:.1f}/day (14 days before {at:%Y-%m-%d}) to {va:.1f}/day after "
                       f"({-drop:+.0f}%) while clicks changed {click_change:+.0f}% - the drop starts on the same day as the rejections."),
            strength="strong" if drop >= 50 and abs(click_change) < 25 else "moderate" if drop >= 25 else "weak",
            supports=[supports, "CVR_DECLINE"],
            data={"conv_per_day_before": round(vb, 2), "conv_per_day_after": round(va, 2), "click_change_pct": round(click_change, 1)},
        )]

    # ------------------------------------------------------------------ tokens
    def token_pattern(self, adv_id: int) -> list[Correlation]:
        a = self.repo.adv_ext(adv_id)
        pbs = self.repo.postbacks(advertiser_id=adv_id)
        bad = [p for p in pbs if p.token_status == "invalid"]
        if not bad:
            return []
        first = bad[0].received_at
        valid_after = [p for p in pbs if p.token_status == "valid" and p.received_at > first]
        isolated = len(valid_after) > 0
        return [Correlation(
            id=f"corr:token:{a}",
            title="Token failure pattern",
            statement=(f"{len(bad)} of {len(pbs)} {a} postbacks carried an invalid token (first {_fmt(first)}); "
                       f"{len(valid_after)} later postbacks from the same advertiser were authenticated successfully. "
                       + ("The failure is isolated, which points to one misconfigured sender (e.g. a test environment or a single offer) rather than a token rotation."
                          if isolated else "No valid postback followed, consistent with a token rotation that the advertiser has not applied.")),
            strength="strong" if (isolated and len(valid_after) >= 5) or (not isolated and len(bad) >= 3) else "moderate",
            supports=["INVALID_TOKEN"],
            data={"invalid": len(bad), "valid_after": len(valid_after), "pattern": "isolated" if isolated else "persistent"},
        )]

    # ------------------------------------------------------------------ publisher delivery
    def publisher_delivery(self, publisher_id: int) -> list[Correlation]:
        ext = self.repo.pub_ext(publisher_id)
        ppbs = self.repo.publisher_postbacks(publisher_id=publisher_id)
        failed = [p for p in ppbs if p.status != "success"]
        if not failed:
            return []
        first = failed[0].sent_at
        after = [p for p in ppbs if p.sent_at >= first]
        ok_after = [p for p in after if p.status == "success"]
        errs = Counter((p.http_status, (p.error_message or "")[:60]) for p in failed)
        # peers over the same period: are other publishers' endpoints healthy?
        peers = [p for p in self.repo.publisher_postbacks() if p.publisher_id != publisher_id and p.sent_at >= first]
        peer_fail = sum(1 for p in peers if p.status != "success")
        peer_rate = peer_fail / len(peers) * 100 if peers else 0.0
        own_rate = len([p for p in after if p.status != "success"]) / len(after) * 100 if after else 0.0
        outage = own_rate >= 80
        out = [Correlation(
            id=f"corr:delivery:{ext}",
            title="Publisher endpoint failure pattern",
            statement=(f"Since {_fmt(first)}, {len(after) - len(ok_after)} of {len(after)} deliveries to {ext} failed ({own_rate:.0f}%); "
                       + ", ".join(f"HTTP {s or 'timeout'} ({n}x)" for (s, _), n in errs.most_common(3)) + ". "
                       + ("Failures are continuous, consistent with an endpoint outage." if outage else "Failures are intermittent.")),
            strength="strong" if outage and len(after) >= 3 else "moderate",
            supports=["PUBLISHER_POSTBACK_FAILED"], data={"since": first.isoformat(), "failure_rate_pct": round(own_rate, 1), "outage": outage},
        )]
        if peers:
            isolated = peer_rate < 5 and own_rate > peer_rate * 3
            out.append(Correlation(
                id=f"corr:peers:{ext}",
                title="Peer publisher comparison",
                statement=(f"Over the same period other publishers' postbacks failed {peer_rate:.1f}% of the time ({peer_fail}/{len(peers)}). "
                           + ("The problem is isolated to this publisher's endpoint, not the platform's sender." if isolated
                              else "Other publishers are also failing, so a platform-side delivery issue cannot be ruled out.")),
                strength="strong" if isolated else "moderate",
                supports=["PUBLISHER_POSTBACK_FAILED"] if isolated else [], contradicts=[] if isolated else ["PUBLISHER_POSTBACK_FAILED"],
                data={"peer_failure_rate_pct": round(peer_rate, 2), "isolated": isolated},
            ))
        return out

    # ------------------------------------------------------------------ duplicates
    def duplicate_pattern(self, txn: str) -> list[Correlation]:
        convs = sorted(self.repo.conversions_by_txn(txn), key=lambda c: c.conversion_time)
        if len(convs) < 2:
            return []
        clicks = {c.click_id for c in convs}
        gap = (convs[-1].conversion_time - convs[0].conversion_time).total_seconds() / 60
        amounts = {Decimal(c.revenue) for c in convs}
        same_click = len(clicks) == 1
        stmt = (f"Transaction {txn} has {len(convs)} conversions {gap:.0f} minutes apart, "
                + ("on the SAME click - consistent with an advertiser retry/resend." if same_click
                   else f"on {len(clicks)} DIFFERENT clicks ({', '.join(sorted(c or '-' for c in clicks))}) - consistent with an order ID re-used across sessions or a multi-item order split.")
                + f" Revenue values: {', '.join(f'{a:.2f}' for a in sorted(amounts))}.")
        return [Correlation(id=f"corr:duplicate:{txn}", title="Duplicate pattern", statement=stmt, strength="strong",
                            supports=["DUPLICATE_TRANSACTION"],
                            data={"same_click": same_click, "minutes_apart": round(gap, 1), "distinct_amounts": len(amounts)})]

    # ------------------------------------------------------------------ revenue
    def revenue_pattern(self, campaign_id: int) -> list[Correlation]:
        camp = self.repo.campaigns[campaign_id]
        tol = Decimal(str(self.t.revenue_tolerance))
        pbs = {p.id: p for p in self.repo.postbacks(campaign_ext=camp.external_id)}
        pairs = [(pbs[c.advertiser_postback_id], c) for c in self.repo.conversions(campaign_id=campaign_id)
                 if c.advertiser_postback_id in pbs and pbs[c.advertiser_postback_id].amount is not None]
        if not pairs:
            return []
        mism = [(p, c) for p, c in pairs if abs(Decimal(p.amount) - Decimal(c.revenue)) > tol]
        systematic = len(mism) / len(pairs) >= 0.5
        return [Correlation(
            id=f"corr:revenue:{camp.external_id}",
            title="Revenue mismatch scope",
            statement=(f"{len(mism)} of {len(pairs)} {camp.external_id} conversions booked revenue different from the advertiser-reported amount "
                       f"(campaign default revenue {Decimal(camp.default_revenue):.2f}, payout model {camp.payout_model}). "
                       + ("The mismatch is systematic - a revenue-model configuration issue is likely." if systematic else
                          "The mismatch is an outlier - the advertiser sent a non-standard amount for these orders; the fixed-revenue campaign booked its default.")),
            strength="strong" if len(pairs) >= 10 else "moderate", supports=["REVENUE_MISMATCH"],
            data={"mismatched": len(mism), "compared": len(pairs), "systematic": systematic},
        )]

    # ------------------------------------------------------------------ delays
    def delay_pattern(self, adv_id: int, click_id: str | None) -> list[Correlation]:
        a = self.repo.adv_ext(adv_id)
        pbs = [p for p in self.repo.postbacks(advertiser_id=adv_id) if p.conversion_time]
        delays = [(p.received_at - p.conversion_time).total_seconds() for p in pbs]
        if len(delays) < 5:
            return []
        med = statistics.median(delays)
        window = self.t.postback_delay_window_hours * 3600
        late = [d for d in delays if d > window]
        this = next(((p.received_at - p.conversion_time).total_seconds() for p in pbs if p.click_id == click_id), None)
        outlier = len(late) / len(delays) < 0.05
        return [Correlation(
            id=f"corr:delay:{a}",
            title="Advertiser delivery latency baseline",
            statement=(f"{a}'s median postback delay is {med / 60:.1f} minutes across {len(delays)} postbacks; {len(late)} exceeded the "
                       f"{self.t.postback_delay_window_hours:g}h window" + (f"; this one took {this / 3600:.1f}h" if this else "") + ". "
                       + ("This delay is an outlier, not the advertiser's normal batching behaviour." if outlier else "Late delivery is common for this advertiser (batching).")),
            strength="strong" if len(delays) >= 20 else "moderate", supports=["DELAYED_POSTBACK"],
            data={"median_delay_min": round(med / 60, 2), "late": len(late), "total": len(delays), "outlier": outlier},
        )]

    # ------------------------------------------------------------------ campaign mapping
    def campaign_mapping_pattern(self, adv_id: int) -> list[Correlation]:
        a = self.repo.adv_ext(adv_id)
        pbs = [p for p in self.repo.postbacks(advertiser_id=adv_id) if p.click_id and p.campaign_ref]
        clicks = {c.click_id: c for c in self.repo.clicks() if c.click_id in {p.click_id for p in pbs}}
        mism = [p for p in pbs if p.click_id in clicks and self.repo.camp_ext(clicks[p.click_id].campaign_id) != p.campaign_ref]
        if not mism:
            return []
        pairs = Counter((self.repo.camp_ext(clicks[p.click_id].campaign_id), p.campaign_ref) for p in mism)
        siblings = all(self.repo.campaign_by_ext(x) and self.repo.campaign_by_ext(y) and
                       self.repo.campaign_by_ext(x).advertiser_id == self.repo.campaign_by_ext(y).advertiser_id for x, y in pairs)
        return [Correlation(
            id=f"corr:campaignmap:{a}",
            title="Campaign mapping frequency",
            statement=(f"{len(mism)} of {len(pbs)} {a} postbacks reference a different campaign than their click ("
                       + ", ".join(f"{x}->{y} {n}x" for (x, y), n in pairs.most_common(3)) + "). "
                       + ("Both campaigns belong to the same advertiser (sibling offers)." if siblings else "Campaigns belong to different advertisers.")
                       + (" It is a one-off, which favours a cross-offer conversion over a broken offer-ID mapping." if len(mism) == 1 else
                          " It recurs, which favours a broken offer-ID mapping.")),
            strength="moderate", supports=["CAMPAIGN_MISMATCH"],
            data={"mismatched": len(mism), "total": len(pbs), "sibling_offers": siblings, "one_off": len(mism) == 1},
        )]

    # ------------------------------------------------------------------ unknown click ids
    def unknown_click_pattern(self, click_id: str | None) -> list[Correlation]:
        if not click_id:
            return []
        sample = self.repo.clicks()[:200]
        prefix_ok = any(c.click_id[:3] == click_id[:3] for c in sample)
        lengths = Counter(len(c.click_id) for c in sample)
        fmt_ok = prefix_ok and len(click_id) in lengths
        numeric = [int(c.click_id[3:]) for c in self.repo.clicks() if c.click_id[3:].isdigit()]
        beyond = click_id[3:].isdigit() and numeric and int(click_id[3:]) > max(numeric)
        return [Correlation(
            id=f"corr:unknownclick:{click_id}",
            title="Unknown click ID characteristics",
            statement=(f"{click_id} {'matches' if fmt_ok else 'does not match'} the platform's click ID format"
                       + (" and is numerically beyond every click recorded so far" if beyond else "")
                       + ". " + ("A well-formed but never-issued ID suggests a test/fabricated postback or an ID from another environment."
                                 if fmt_ok else "A foreign format suggests the advertiser is sending its own identifier.")),
            strength="moderate", supports=["UNKNOWN_CLICK_ID"], data={"format_matches": fmt_ok, "beyond_max_issued": bool(beyond)},
        )]

    # ------------------------------------------------------------------ CVR decline
    def cvr_decline_pattern(self, campaign_id: int) -> list[Correlation]:
        rows = self.repo.metrics(campaign_id)
        if not rows:
            return []
        end = max(m.day for m in rows)
        rstart = end - timedelta(days=self.t.recent_window_days - 1)
        bstart = rstart - timedelta(days=self.t.baseline_window_days)
        ext = self.repo.camp_ext(campaign_id)
        out: list[Correlation] = []
        rejected = sum(m.adv_postbacks_failed for m in rows if m.day >= rstart)
        out.append(Correlation(
            id=f"corr:rejections:{ext}",
            title="Platform-side rejections in decline window",
            statement=(f"{rejected} advertiser postbacks for {ext} were rejected in the last {self.t.recent_window_days} days. "
                       + ("Rejections explain at least part of the decline." if rejected else
                          "The platform is not discarding conversions it receives, so the missing conversions were either never sent by the advertiser or never happened.")),
            strength="strong", supports=["MISSING_CLICK_ID"] if rejected else ["CVR_DECLINE"],
            contradicts=[] if rejected else ["platform_rejection"], data={"rejected_recent": rejected},
        ))
        # Is the decline broad (all publishers -> advertiser/funnel side) or concentrated (one publisher -> traffic quality)?
        clicks = self.repo.clicks(campaign_id=campaign_id)
        convs = self.repo.conversions(campaign_id=campaign_id)
        per: dict[str, dict[str, int]] = {}
        for c in clicks:
            k = "recent" if c.clicked_at.date() >= rstart else "base" if c.clicked_at.date() >= bstart else None
            if k:
                d = per.setdefault(self.repo.pub_ext(c.publisher_id) or "?", {"base_c": 0, "recent_c": 0, "base_v": 0, "recent_v": 0})
                d[f"{k}_c"] += 1
        for v in convs:
            k = "recent" if v.conversion_time.date() >= rstart else "base" if v.conversion_time.date() >= bstart else None
            if k and self.repo.pub_ext(v.publisher_id) in per:
                per[self.repo.pub_ext(v.publisher_id)][f"{k}_v"] += 1
        declining = [p for p, d in per.items() if d["base_c"] and d["recent_c"] and d["base_v"] >= 3 and
                     (d["recent_v"] / d["recent_c"]) < 0.6 * (d["base_v"] / d["base_c"])]
        considered = [p for p, d in per.items() if d["base_v"] >= 3]
        if considered:
            broad = len(declining) == len(considered)
            out.append(Correlation(
                id=f"corr:pubbreadth:{ext}",
                title="Decline breadth across publishers",
                statement=(f"CVR fell by more than 40% for {len(declining)} of {len(considered)} publishers ({', '.join(sorted(declining)) or 'none'}). "
                           + ("The decline is uniform across traffic sources, which points to the advertiser side (funnel, landing page, or postbacks not being sent) rather than one publisher's traffic quality."
                              if broad else "The decline is concentrated in specific publishers, which points to a traffic-mix or traffic-quality change.")),
                strength="strong" if len(considered) >= 3 else "moderate", supports=["CVR_DECLINE"],
                data={"declining_publishers": sorted(declining), "publishers_considered": sorted(considered), "broad": broad},
            ))
        return out


# ---------------------------------------------------------------------- evidence strength
def evidence_strength(r: InvestigationResult, code: str) -> float:
    """Deterministic strength of the evidence behind an issue: direct observation + corroboration - contradiction."""
    issue = next((i for i in r.issues if i.code == code), None)
    if issue is None:
        return 0.0
    score = 1.0 if issue.kind == "fact" and issue.evidence_refs else 0.5
    for c in r.correlations:
        if code in c.supports:
            score += STRENGTH_POINTS[c.strength]
        if code in c.contradicts:
            score -= STRENGTH_POINTS[c.strength]
    return round(score, 2)


def confidence_ceiling(score: float) -> str:
    return "high" if score >= 3 else "medium" if score >= 1.5 else "low"
