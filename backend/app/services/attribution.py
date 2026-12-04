"""AI Attribution Detective - deterministic correlation engine.

Correlates: click -> campaign mapping -> publisher mapping -> advertiser postback -> click-ID matching ->
conversion -> transaction uniqueness -> publisher postback -> reporting.

Only *facts* are produced here (plus playbook hypotheses explicitly marked as such). Narrative
explanations are produced later by the Root Cause agent (Claude or demo templates).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qsl

from app.core.tenant_settings import TenantThresholds
from app.models.entities import AdvertiserPostback, Click, Conversion
from app.repositories.tracking import TrackingRepository
from app.schemas.investigation import (
    Entities,
    Evidence,
    InvestigationResult,
    Issue,
    LifecycleCheck,
    max_severity,
)

STEPS = [
    ("click_exists", "Click generated"),
    ("campaign_mapping", "Campaign mapping"),
    ("publisher_mapping", "Publisher mapping"),
    ("advertiser_postback", "Advertiser postback received"),
    ("postback_click_id", "Postback contains click ID"),
    ("click_id_match", "Click ID matches a recorded click"),
    ("transaction_unique", "Transaction ID unique within scope"),
    ("conversion_status", "Conversion attributed & status valid"),
    ("publisher_postback_triggered", "Publisher postback triggered"),
    ("publisher_postback_success", "Publisher postback delivered"),
    ("reporting", "Reporting reflects conversion"),
]


def _money(v) -> str:
    return f"{Decimal(v):.2f}" if v is not None else "-"


class AttributionEngine:
    def __init__(self, repo: TrackingRepository, thresholds: TenantThresholds):
        self.repo = repo
        self.t = thresholds

    # ------------------------------------------------------------------ helpers
    def _uniqueness_scope(self, advertiser_id: int) -> str:
        adv = self.repo.advertisers.get(advertiser_id)
        return (adv.txn_uniqueness_scope if adv and adv.txn_uniqueness_scope else self.t.txn_uniqueness_scope)

    def _duplicates_for(self, conv: Conversion) -> list[Conversion]:
        if not conv.transaction_id:
            return []
        scope = self._uniqueness_scope(conv.advertiser_id)
        if scope == "none":
            return []
        same = self.repo.conversions_by_txn(conv.transaction_id)
        if scope == "advertiser":
            same = [c for c in same if c.advertiser_id == conv.advertiser_id]
        elif scope == "campaign":
            same = [c for c in same if c.campaign_id == conv.campaign_id]
        return [c for c in same if c.id != conv.id]

    def _click_ev(self, click: Click) -> Evidence:
        return Evidence(source="clicks", reference=f"click:{click.click_id}", label=f"Click {click.click_id} recorded",
                        observed_at=click.clicked_at, data={
                            "click_id": click.click_id, "campaign_id": self.repo.camp_ext(click.campaign_id),
                            "publisher_id": self.repo.pub_ext(click.publisher_id), "country": click.country,
                            "device": click.device, "ip": click.ip, "clicked_at": click.clicked_at.isoformat()})

    def _apb_ev(self, p: AdvertiserPostback, label: str | None = None) -> Evidence:
        return Evidence(source="advertiser_postbacks", reference=f"apb:{p.postback_ref}",
                        label=label or f"Advertiser postback {p.postback_ref} ({p.processing_status})",
                        observed_at=p.received_at, data={
                            "postback_ref": p.postback_ref, "advertiser_id": self.repo.adv_ext(p.advertiser_id),
                            "campaign_ref": p.campaign_ref, "click_id_field": p.click_id, "transaction_id": p.transaction_id,
                            "amount": _money(p.amount), "status_sent": p.status_sent, "token_status": p.token_status,
                            "processing_status": p.processing_status, "error_code": p.error_code, "http_status": p.http_status,
                            "raw_query_masked": p.raw_query,
                            "conversion_time": p.conversion_time.isoformat() if p.conversion_time else None,
                            "received_at": p.received_at.isoformat()})

    def _conv_ev(self, c: Conversion, label: str | None = None) -> Evidence:
        return Evidence(source="conversions", reference=f"conv:{c.conversion_ref}",
                        label=label or f"Conversion {c.conversion_ref} ({c.status})", observed_at=c.conversion_time, data={
                            "conversion_id": c.conversion_ref, "click_id": c.click_id, "transaction_id": c.transaction_id,
                            "campaign_id": self.repo.camp_ext(c.campaign_id), "publisher_id": self.repo.pub_ext(c.publisher_id),
                            "status": c.status, "revenue": _money(c.revenue), "payout": _money(c.payout),
                            "conversion_time": c.conversion_time.isoformat(), "recorded_at": c.created_at.isoformat()})

    def _entities(self, click: Click | None = None, campaign_id: int | None = None, publisher_id: int | None = None,
                  advertiser_id: int | None = None, click_id: str | None = None, txn: str | None = None) -> Entities:
        if click:
            campaign_id = campaign_id or click.campaign_id
            publisher_id = publisher_id or click.publisher_id
            click_id = click.click_id
        camp = self.repo.campaigns.get(campaign_id) if campaign_id else None
        if camp and not advertiser_id:
            advertiser_id = camp.advertiser_id
        adv = self.repo.advertisers.get(advertiser_id) if advertiser_id else None
        pub = self.repo.publishers.get(publisher_id) if publisher_id else None
        return Entities(campaign_id=camp.external_id if camp else None, campaign_name=camp.name if camp else None,
                        advertiser_id=adv.external_id if adv else None, advertiser_name=adv.name if adv else None,
                        publisher_id=pub.external_id if pub else None, publisher_name=pub.name if pub else None,
                        click_id=click_id, transaction_id=txn)

    # ------------------------------------------------------------------ click lifecycle
    def investigate_click(self, click_id: str) -> InvestigationResult:
        click_id = click_id.strip()
        click = self.repo.get_click(click_id)
        if click is None and click_id.upper() != click_id:
            click_id = click_id.upper()  # IDs are case-sensitive; fall back to the canonical upper-case form
            click = self.repo.get_click(click_id)
        postbacks = self.repo.postbacks_for_click(click_id)
        convs = self.repo.conversions_for_click(click_id)
        checks: dict[str, LifecycleCheck] = {}
        issues: list[Issue] = []
        evidence: list[Evidence] = []
        ts: dict[str, datetime | None] = {}

        def check(key: str, status: str, detail: str, timestamp: datetime | None = None, refs: list[str] | None = None):
            idx = [k for k, _ in STEPS].index(key)
            checks[key] = LifecycleCheck(step=idx + 1, key=key, title=STEPS[idx][1], status=status, detail=detail,
                                         timestamp=timestamp, evidence_refs=refs or [])

        # 1. click exists
        if click:
            evidence.append(self._click_ev(click))
            ts["click_at"] = click.clicked_at
            check("click_exists", "pass", f"Click {click_id} recorded at {click.clicked_at:%Y-%m-%d %H:%M:%S} UTC.",
                  click.clicked_at, [f"click:{click_id}"])
        else:
            check("click_exists", "fail", f"No click with ID {click_id} exists in this tenant's click dataset.")
            if postbacks:
                issues.append(Issue(code="UNKNOWN_CLICK_ID", category="Unmatched attribution evidence",
                                    title="Postback references an unknown click ID",
                                    description=f"{len(postbacks)} advertiser postback(s) reference click ID {click_id}, but no such click was recorded.",
                                    severity="high", evidence_refs=[f"apb:{p.postback_ref}" for p in postbacks]))
            else:
                issues.append(Issue(code="CLICK_NOT_FOUND", category="Data not found", title="Click not found",
                                    description=f"Click ID {click_id} was not found and no postbacks reference it.", severity="medium"))

        # 2. campaign mapping
        if click:
            camp = self.repo.campaigns.get(click.campaign_id)
            mismatched = [p for p in postbacks if p.campaign_ref and camp and p.campaign_ref != camp.external_id]
            if mismatched:
                p = mismatched[0]
                check("campaign_mapping", "fail",
                      f"Click belongs to {camp.external_id} but advertiser postback {p.postback_ref} references {p.campaign_ref}.",
                      p.received_at, [f"click:{click_id}", f"apb:{p.postback_ref}"])
                issues.append(Issue(code="CAMPAIGN_MISMATCH", category="Campaign attribution mismatch",
                                    title="Inconsistent campaign references",
                                    description=f"Click {click_id} was generated for {camp.external_id} ({camp.name}) but the advertiser postback references {p.campaign_ref}.",
                                    severity="high", evidence_refs=[f"click:{click_id}", f"apb:{p.postback_ref}"]))
            else:
                check("campaign_mapping", "pass", f"Click mapped to campaign {camp.external_id} ({camp.name}); postbacks reference the same campaign.",
                      refs=[f"click:{click_id}"])
        else:
            refs = sorted({p.campaign_ref for p in postbacks if p.campaign_ref})
            check("campaign_mapping", "unknown", "Cannot verify campaign mapping without a click record." + (f" Postback references {', '.join(refs)}." if refs else ""))

        # 3. publisher mapping
        if click:
            pub_ext = self.repo.pub_ext(click.publisher_id)
            if not self.repo.has_assignment_data():
                check("publisher_mapping", "unknown", f"Publisher assignment data is not available for this data source; {pub_ext} sent traffic to {self.repo.camp_ext(click.campaign_id)}.")
            elif self.repo.is_publisher_assigned(click.campaign_id, click.publisher_id):
                check("publisher_mapping", "pass", f"Publisher {pub_ext} is assigned to {self.repo.camp_ext(click.campaign_id)}.")
            else:
                check("publisher_mapping", "fail", f"Publisher {pub_ext} is NOT assigned to {self.repo.camp_ext(click.campaign_id)}.")
                issues.append(Issue(code="PUBLISHER_NOT_ASSIGNED", category="Publisher mapping", title="Publisher not assigned to campaign",
                                    description=f"{pub_ext} generated a click on {self.repo.camp_ext(click.campaign_id)} without an assignment.",
                                    severity="medium", evidence_refs=[f"click:{click_id}"]))
        else:
            check("publisher_mapping", "unknown", "Cannot verify publisher mapping without a click record.")

        # 4. advertiser postback received (+ token + delay)
        exact = [p for p in postbacks if p.click_id == click_id]
        raw_only = [p for p in postbacks if p.click_id is None]
        for p in postbacks:
            evidence.append(self._apb_ev(p))
        if postbacks:
            first = min(postbacks, key=lambda p: p.received_at)
            ts["postback_received_at"] = first.received_at
            ts["advertiser_conversion_time"] = first.conversion_time
            status = "pass"
            details = [f"{len(postbacks)} advertiser postback(s) found; first received {first.received_at:%Y-%m-%d %H:%M:%S} UTC."]
            invalid = [p for p in postbacks if p.token_status == "invalid"]
            if invalid:
                status = "fail"
                details.append(f"{len(invalid)} rejected with invalid security token (HTTP {invalid[0].http_status}).")
                issues.append(Issue(code="INVALID_TOKEN", category="Authentication/configuration issue",
                                    title="Advertiser postback rejected: invalid security token",
                                    description=f"Postback {invalid[0].postback_ref} from {self.repo.adv_ext(invalid[0].advertiser_id)} carried an invalid security token (value masked) and was rejected.",
                                    severity="high", evidence_refs=[f"apb:{p.postback_ref}" for p in invalid]))
            window = timedelta(hours=self.t.postback_delay_window_hours)
            delayed = [p for p in postbacks if p.conversion_time and p.received_at - p.conversion_time > window]
            if delayed:
                p = delayed[0]
                hours = (p.received_at - p.conversion_time).total_seconds() / 3600
                status = "warn" if status == "pass" else status
                details.append(f"Postback arrived {hours:.1f}h after the advertiser-reported conversion time (window {self.t.postback_delay_window_hours:g}h).")
                issues.append(Issue(code="DELAYED_POSTBACK", category="Delayed conversion",
                                    title="Postback delayed beyond processing window",
                                    description=f"Conversion reported at {p.conversion_time:%Y-%m-%d %H:%M} UTC was received at {p.received_at:%Y-%m-%d %H:%M} UTC ({hours:.1f}h later; configured window {self.t.postback_delay_window_hours:g}h).",
                                    severity="medium", evidence_refs=[f"apb:{p.postback_ref}"]))
            check("advertiser_postback", status, " ".join(details), first.received_at, [f"apb:{p.postback_ref}" for p in postbacks])
        else:
            check("advertiser_postback", "fail" if click and not convs else "warn" if convs else "unknown",
                  "No advertiser postback references this click ID (by click_id field or any raw parameter).")
            if click and convs:
                issues.append(Issue(code="CONVERSION_WITHOUT_POSTBACK", category="Conversion source", title="Conversion recorded without an advertiser postback",
                                    description=f"{len(convs)} conversion(s) exist for {click_id} but no advertiser postback references it - recorded via another channel (pixel, manual import or API).",
                                    severity="low", evidence_refs=[f"conv:{c.conversion_ref}" for c in convs]))
            elif click:
                issues.append(Issue(code="NO_POSTBACK", category="No conversion signal", title="No advertiser postback received",
                                    description=f"No advertiser postback references {click_id}. This is expected if the user did not convert.",
                                    severity="low", kind="fact"))

        # 5 + 6. click id present & matching
        if not postbacks:
            check("postback_click_id", "skip", "No postback to inspect.")
            check("click_id_match", "skip", "No postback to inspect.")
        elif exact:
            check("postback_click_id", "pass", f"Postback carries click ID {click_id} in the expected click_id parameter.", refs=[f"apb:{p.postback_ref}" for p in exact])
            if click:
                check("click_id_match", "pass", f"Click ID {click_id} matches a recorded click.")
            else:
                check("click_id_match", "fail", f"Click ID {click_id} in the postback does not match any recorded click.")
        if raw_only and exact and any(p.processing_status == "accepted" for p in exact):
            # A rejected duplicate/retry must not overwrite a successful attribution (audit #10)
            p = raw_only[0]
            issues.append(Issue(code="REJECTED_RETRY", category="Postback hygiene", title="Additional postback without click ID was rejected",
                                description=f"Besides the accepted postback, {len(raw_only)} postback(s) such as {p.postback_ref} arrived without click_id and were rejected ({p.error_code}); attribution itself succeeded.",
                                severity="low", evidence_refs=[f"apb:{x.postback_ref}" for x in raw_only[:5]]))
        elif raw_only:
            p = raw_only[0]
            params = [k for k, v in parse_qsl(p.raw_query, keep_blank_values=True) if v == click_id]
            check("postback_click_id", "fail",
                  f"Postback {p.postback_ref} has NO click_id parameter; value {click_id} was found in parameter '{params[0] if params else '?'}' instead.",
                  p.received_at, [f"apb:{p.postback_ref}"])
            check("click_id_match", "fail", "Platform could not match the postback to a click because the click ID field was empty (correlated here by raw parameter value).",
                  refs=[f"apb:{p.postback_ref}"])
            evidence.append(Evidence(source="correlation_engine", reference=f"corr:{p.postback_ref}", kind="fact",
                                     label=f"Raw parameter '{params[0] if params else '?'}' of {p.postback_ref} contains value {click_id}",
                                     data={"parameter": params[0] if params else None, "error_code": p.error_code}))
            issues.append(Issue(code="MISSING_CLICK_ID", category="Missing click ID in advertiser postback",
                                title="Missing click ID in advertiser postback",
                                description=f"Advertiser postback {p.postback_ref} ({self.repo.adv_ext(p.advertiser_id)}, {p.campaign_ref}) arrived without the click_id parameter and was rejected ({p.error_code}). The click ID value appeared under parameter '{params[0] if params else '?'}'.",
                                severity="high", evidence_refs=[f"apb:{p.postback_ref}", f"click:{click_id}"]))

        # 7-11 conversion-dependent
        if not convs:
            check("transaction_unique", "skip", "No attributed conversion to check.")
            reason = "No conversion was attributed to this click." + (" Advertiser postback(s) were rejected." if postbacks and not exact else "")
            check("conversion_status", "fail" if postbacks else "skip", reason)
            check("publisher_postback_triggered", "skip", "No attributed conversion -> no publisher postback expected.")
            check("publisher_postback_success", "skip", "Not applicable.")
            check("reporting", "skip" if not postbacks else "warn",
                  "Reporting cannot include a conversion that was never attributed." if postbacks else "Nothing to report.")
        else:
            convs = sorted(convs, key=lambda c: (c.conversion_time, c.id))  # deterministic order (audit #11)
            conv = convs[0]
            for c in convs:
                evidence.append(self._conv_ev(c))
            ts["conversion_time"] = conv.conversion_time
            ts["conversion_recorded_at"] = conv.created_at
            if len(convs) > 1 and len({c.goal for c in convs}) < len(convs):
                issues.append(Issue(code="MULTIPLE_CONVERSIONS", category="Potential duplicate conversion",
                                    title=f"{len(convs)} conversions attributed to one click",
                                    description=f"Click {click_id} has {len(convs)} conversions ({', '.join(c.conversion_ref for c in convs)}) for the same goal; "
                                                f"transactions {', '.join(sorted({c.transaction_id or '-' for c in convs}))}.",
                                    severity="medium", evidence_refs=[f"conv:{c.conversion_ref}" for c in convs]))
            # uniqueness is checked for EVERY conversion of this click, not only the first
            dup_map: dict[int, Conversion] = {}
            dup_txn = conv.transaction_id
            for c in convs:
                found = self._duplicates_for(c)
                if found and not dup_map:
                    dup_txn = c.transaction_id
                dup_map.update({d.id: d for d in found if d.id != conv.id})
            dups = list(dup_map.values())
            scope = self._uniqueness_scope(conv.advertiser_id)
            if dups:
                for d in dups:
                    evidence.append(self._conv_ev(d, f"Conversion {d.conversion_ref} shares transaction {conv.transaction_id}"))
                check("transaction_unique", "fail", f"Transaction {dup_txn} appears {len(dups) + 1} times within '{scope}' scope.",
                      refs=[f"conv:{c.conversion_ref}" for c in [conv, *dups]])
                issues.append(Issue(code="DUPLICATE_TRANSACTION", category="Potential duplicate conversion",
                                    title="Duplicate transaction ID",
                                    description=f"Transaction {dup_txn} is attached to {len(dups) + 1} conversions ({', '.join(c.conversion_ref for c in [conv, *dups])}) for clicks {', '.join(sorted({c.click_id or '-' for c in [conv, *dups]}))} within the '{scope}' uniqueness scope.",
                                    severity="high", evidence_refs=[f"conv:{c.conversion_ref}" for c in [conv, *dups]]))
            else:
                check("transaction_unique", "pass", f"Transaction {conv.transaction_id} is unique within '{scope}' scope.")

            st = {"approved": "pass", "pending": "warn", "rejected": "fail"}.get(conv.status, "warn")
            detail = f"Conversion {conv.conversion_ref} attributed to {self.repo.camp_ext(conv.campaign_id)}/{self.repo.pub_ext(conv.publisher_id)} with status '{conv.status}', revenue {_money(conv.revenue)}, payout {_money(conv.payout)}."
            if click:
                ctit = (conv.conversion_time - click.clicked_at).total_seconds()
                if ctit < 0:
                    st = "fail"
                    detail += f" Conversion time precedes the click by {-ctit / 60:.0f} minutes."
                    issues.append(Issue(code="CONVERSION_BEFORE_CLICK", category="Event ordering anomaly", title="Conversion recorded before its click",
                                        description=f"Conversion {conv.conversion_ref} is timestamped {conv.conversion_time:%Y-%m-%d %H:%M} UTC, {-ctit / 60:.0f} minutes BEFORE click {click_id} ({click.clicked_at:%Y-%m-%d %H:%M} UTC).",
                                        severity="high", evidence_refs=[f"conv:{conv.conversion_ref}", f"click:{click_id}"]))
                elif ctit > self.t.attribution_window_days * 86400:
                    st = "warn" if st == "pass" else st
                    detail += f" Conversion occurred {ctit / 86400:.1f} days after the click (window {self.t.attribution_window_days} days)."
                    issues.append(Issue(code="ATTRIBUTION_WINDOW_EXCEEDED", category="Attribution window", title="Conversion outside attribution window",
                                        description=f"Conversion {conv.conversion_ref} occurred {ctit / 86400:.1f} days after click {click_id}, beyond the configured {self.t.attribution_window_days}-day window.",
                                        severity="medium", evidence_refs=[f"conv:{conv.conversion_ref}", f"click:{click_id}"]))
            for extra in convs[1:]:
                if extra.status not in ("approved", "pending", "rejected"):
                    detail += f" {extra.conversion_ref} has unrecognised status '{extra.status}'."
            apb = next((p for p in postbacks if p.id == conv.advertiser_postback_id), None)
            if apb and apb.amount is not None and abs(Decimal(apb.amount) - Decimal(conv.revenue)) > Decimal(str(self.t.revenue_tolerance)):
                st = "warn" if st == "pass" else st
                diff = Decimal(apb.amount) - Decimal(conv.revenue)
                detail += f" Advertiser reported amount {_money(apb.amount)} (difference {diff:+.2f})."
                issues.append(Issue(code="REVENUE_MISMATCH", category="Financial reconciliation discrepancy",
                                    title="Advertiser amount differs from booked revenue",
                                    description=f"Advertiser postback {apb.postback_ref} reported {_money(apb.amount)} but conversion {conv.conversion_ref} booked revenue {_money(conv.revenue)} (difference {diff:+.2f}).",
                                    severity="medium", evidence_refs=[f"apb:{apb.postback_ref}", f"conv:{conv.conversion_ref}"]))
            if conv.status == "rejected":
                issues.append(Issue(code="CONVERSION_REJECTED", category="Conversion status", title="Conversion rejected",
                                    description=f"Conversion {conv.conversion_ref} has status rejected.", severity="low", evidence_refs=[f"conv:{conv.conversion_ref}"]))
            elif conv.status == "pending":
                issues.append(Issue(code="CONVERSION_PENDING", category="Conversion status", title="Conversion pending approval",
                                    description=f"Conversion {conv.conversion_ref} is pending advertiser approval.", severity="info", evidence_refs=[f"conv:{conv.conversion_ref}"]))
            check("conversion_status", st, detail, conv.created_at, [f"conv:{conv.conversion_ref}"])

            ppbs = self.repo.publisher_postbacks_for_conversion(conv.id)
            for p in ppbs:
                evidence.append(Evidence(source="publisher_postbacks", reference=f"ppb:{p.id}",
                                         label=f"Publisher postback to {self.repo.pub_ext(p.publisher_id)}: {p.status}", observed_at=p.sent_at,
                                         data={"status": p.status, "http_status": p.http_status, "attempts": p.attempts,
                                               "error": p.error_message, "url_masked": p.url_masked, "sent_at": p.sent_at.isoformat()}))
            if not ppbs:
                if conv.status == "approved":
                    check("publisher_postback_triggered", "fail", "Approved conversion but no publisher postback was triggered.")
                    issues.append(Issue(code="PUBLISHER_POSTBACK_NOT_SENT", category="Publisher notification failure",
                                        title="Publisher postback not triggered", description=f"No publisher postback exists for approved conversion {conv.conversion_ref}.",
                                        severity="medium", evidence_refs=[f"conv:{conv.conversion_ref}"]))
                else:
                    check("publisher_postback_triggered", "skip", f"Publisher postbacks fire on approval; conversion is {conv.status}.")
                check("publisher_postback_success", "skip", "No publisher postback attempt.")
            else:
                last = ppbs[-1]
                ts["publisher_postback_at"] = last.sent_at
                check("publisher_postback_triggered", "pass", f"{len(ppbs)} publisher postback(s) triggered.", last.sent_at, [f"ppb:{p.id}" for p in ppbs])
                if last.status == "success":
                    check("publisher_postback_success", "pass", f"Delivered to {self.repo.pub_ext(last.publisher_id)} (HTTP {last.http_status}).", last.sent_at, [f"ppb:{last.id}"])
                else:
                    check("publisher_postback_success", "fail", f"Delivery to {self.repo.pub_ext(last.publisher_id)} failed after {last.attempts} attempt(s): {last.error_message}.",
                          last.sent_at, [f"ppb:{last.id}"])
                    issues.append(Issue(code="PUBLISHER_POSTBACK_FAILED", category="Publisher notification failure",
                                        title="Publisher postback delivery failed",
                                        description=f"Conversion {conv.conversion_ref} is attributed, but the publisher postback to {self.repo.pub_ext(last.publisher_id)} failed after {last.attempts} attempts ({last.error_message}).",
                                        severity="high", evidence_refs=[f"ppb:{last.id}", f"conv:{conv.conversion_ref}"]))

            day = conv.conversion_time.date()
            m = next((m for m in self.repo.metrics(conv.campaign_id) if m.day == day), None)
            if m and m.conversions >= 1:
                check("reporting", "pass", f"Daily report for {self.repo.camp_ext(conv.campaign_id)} on {day} includes {m.conversions} conversion(s).",
                      refs=[f"metric:{self.repo.camp_ext(conv.campaign_id)}:{day}"])
            else:
                check("reporting", "fail", f"No reporting roll-up for {self.repo.camp_ext(conv.campaign_id)} on {day}.")
                issues.append(Issue(code="REPORTING_GAP", category="Reporting", title="Reporting does not reflect conversion",
                                    description=f"Conversion {conv.conversion_ref} is missing from the {day} roll-up.", severity="medium"))

        ordered = [checks[k] for k, _ in STEPS if k in checks]
        ent = self._entities(click=click, click_id=click_id,
                             campaign_id=click.campaign_id if click else (self.repo.campaign_by_ext(postbacks[0].campaign_ref).id if postbacks and self.repo.campaign_by_ext(postbacks[0].campaign_ref) else None),
                             advertiser_id=postbacks[0].advertiser_id if postbacks else None,
                             txn=(convs[0].transaction_id if convs else (postbacks[0].transaction_id if postbacks else None)))
        primary = _primary_issue(issues)
        sev = max_severity(issues)
        if primary:
            summary = primary.description
        else:
            summary = f"Click {click_id} completed the full attribution lifecycle with no issues detected."
        return InvestigationResult(
            intent="ATTRIBUTION_INVESTIGATION", workflow="click_lifecycle",
            title=f"Attribution investigation - click {click_id}", summary=summary, entities=ent,
            severity=sev, confidence="high" if click or postbacks else "medium",
            issue_category=primary.category if primary else "No issue detected",
            issues=issues, checks=ordered, evidence=evidence, timestamps=ts,
            metrics={"postbacks_found": len(postbacks), "conversions_found": len(convs),
                     "checks_failed": sum(1 for c in ordered if c.status == "fail")},
        )

    # ------------------------------------------------------------------ transaction
    def investigate_transaction(self, txn: str) -> InvestigationResult:
        txn = txn.strip()
        convs = self.repo.conversions_by_txn(txn)
        pbs = self.repo.postbacks_by_txn(txn)
        click_ids = sorted({c.click_id for c in convs if c.click_id} | {p.click_id for p in pbs if p.click_id})
        if len(click_ids) == 1:
            res = self.investigate_click(click_ids[0])
            res.entities.transaction_id = txn
            return res
        if not convs and not pbs:
            return InvestigationResult(intent="ATTRIBUTION_INVESTIGATION", workflow="transaction_lookup",
                                       title=f"Transaction {txn}", summary=f"No conversions or postbacks reference transaction {txn}.",
                                       entities=Entities(transaction_id=txn), severity="low", confidence="medium",
                                       issue_category="Data not found",
                                       issues=[Issue(code="CLICK_NOT_FOUND", category="Data not found", title="Transaction not found",
                                                     description=f"Transaction {txn} not found.", severity="low")])
        if not click_ids:
            # Postbacks exist but none carried a click_id field: recover the click from raw parameters (audit #1)
            raw = sorted({v for p in pbs for v in _vals(p.raw_query)} & self.repo.click_exists_many({v for p in pbs for v in _vals(p.raw_query)}))
            if raw:
                res = self.investigate_click(raw[0])
                res.entities.transaction_id = txn
                return res
            p = pbs[0]
            return InvestigationResult(
                intent="ATTRIBUTION_INVESTIGATION", workflow="transaction_lookup", title=f"Transaction {txn}",
                summary=f"Transaction {txn} only appears in advertiser postback(s) that carry no usable click ID ({p.error_code or p.processing_status}).",
                entities=self._entities(advertiser_id=p.advertiser_id, txn=txn), severity="high", confidence="high",
                issue_category="Missing click ID in advertiser postback", evidence=[self._apb_ev(x) for x in pbs[:5]],
                issues=[Issue(code="MISSING_CLICK_ID", category="Missing click ID in advertiser postback", title="Postback without click ID",
                              description=f"{len(pbs)} postback(s) for {txn} lack a click ID that matches a recorded click.",
                              severity="high", evidence_refs=[f"apb:{x.postback_ref}" for x in pbs[:5]])])
        # multiple clicks -> investigate the first click, which surfaces the duplicate
        res = self.investigate_click(click_ids[0])
        res.entities.transaction_id = txn
        return res

    # ------------------------------------------------------------------ campaign / scope
    def investigate_missing_conversions(self, campaign_ext: str | None = None, publisher_ext: str | None = None,
                                        advertiser_ext: str | None = None) -> InvestigationResult:
        camp = self.repo.campaign_by_ext(campaign_ext) if campaign_ext else None
        if campaign_ext and not camp:
            return _not_found("campaign", campaign_ext)
        pub = self.repo.publisher_by_ext(publisher_ext) if publisher_ext else None
        if publisher_ext and not pub:
            return _not_found("publisher", publisher_ext)
        adv = self.repo.advertiser_by_ext(advertiser_ext) if advertiser_ext else None
        if advertiser_ext and not adv:
            return _not_found("advertiser", advertiser_ext)
        adv_campaign_ids = {c.id for c in self.repo.campaigns.values() if adv and c.advertiser_id == adv.id}

        pbs = self.repo.postbacks(campaign_ext=camp.external_id if camp else None, advertiser_id=adv.id if adv else None)
        click_pub: dict[str, int] = {}
        if pub:
            click_pub = {c.click_id: c.publisher_id for c in self.repo.clicks(campaign_id=camp.id if camp else None, publisher_id=pub.id)}
            pbs = [p for p in pbs if (p.click_id in click_pub) or any(v in click_pub for v in _vals(p.raw_query))]
        rejected = [p for p in pbs if p.processing_status != "accepted"]
        by_err = Counter(p.error_code or "unknown" for p in rejected)
        issues: list[Issue] = []
        evidence: list[Evidence] = []
        tables: dict[str, list[dict]] = {}

        # Clicks vs conversions trend (from reporting roll-up)
        metrics = self.repo.metrics(camp.id) if camp else [m for m in self.repo.metrics() if not adv or m.campaign_id in adv_campaign_ids]
        daily: dict[str, dict] = defaultdict(lambda: {"clicks": 0, "conversions": 0, "rejected_postbacks": 0})
        for m in metrics:
            d = daily[m.day.isoformat()]
            d["clicks"] += m.clicks
            d["conversions"] += m.conversions
            d["rejected_postbacks"] += m.adv_postbacks_failed
        trend = [{"day": k, **v} for k, v in sorted(daily.items())][-14:]
        tables["daily_trend"] = trend

        for code, n in by_err.most_common():
            sample = [p for p in rejected if (p.error_code or "unknown") == code]
            first, last = sample[0], sample[-1]
            for p in sample[:3]:
                evidence.append(self._apb_ev(p))
            if code == "missing_click_id":
                known = self.repo.click_exists_many({v for p in sample for _, v in parse_qsl(p.raw_query)})
                params = Counter(k for p in sample for k, v in parse_qsl(p.raw_query) if v in known)
                param_txt = ", ".join(f"'{k}' ({c}x)" for k, c in params.most_common(3)) or "no recognizable parameter"
                issues.append(Issue(code="MISSING_CLICK_ID", category="Missing click ID in advertiser postback",
                                    title=f"{n} advertiser postbacks rejected: missing click ID",
                                    description=f"{n} postbacks{' for ' + camp.external_id if camp else ''} were rejected because the click_id parameter was absent, first at {first.received_at:%Y-%m-%d %H:%M} UTC and most recently at {last.received_at:%Y-%m-%d %H:%M} UTC. Click-ID-like values were found under {param_txt}.",
                                    severity="high", evidence_refs=[f"apb:{p.postback_ref}" for p in sample[:5]]))
            elif code == "invalid_security_token":
                issues.append(Issue(code="INVALID_TOKEN", category="Authentication/configuration issue", title=f"{n} postback(s) rejected: invalid security token",
                                    description=f"{n} postback(s) rejected due to an invalid security token (values masked), first at {first.received_at:%Y-%m-%d %H:%M} UTC.",
                                    severity="high", evidence_refs=[f"apb:{p.postback_ref}" for p in sample[:5]]))
            elif code == "unknown_click_id":
                issues.append(Issue(code="UNKNOWN_CLICK_ID", category="Unmatched attribution evidence", title=f"{n} postback(s) reference unknown click IDs",
                                    description=f"{n} postback(s) referenced click IDs not present in the click dataset (e.g. {first.click_id}).",
                                    severity="medium", evidence_refs=[f"apb:{p.postback_ref}" for p in sample[:5]]))
            else:
                issues.append(Issue(code="POSTBACK_FAILURE_RATE", category="Postback processing failure", title=f"{n} postback(s) rejected ({code})",
                                    description=f"{n} postback(s) rejected with error '{code}'.", severity="medium"))

        tables["rejected_postbacks"] = [
            {"postback_ref": p.postback_ref, "received_at": p.received_at.isoformat(), "campaign_ref": p.campaign_ref,
             "advertiser_id": self.repo.adv_ext(p.advertiser_id), "error_code": p.error_code, "http_status": p.http_status,
             "click_id_field": p.click_id, "transaction_id": p.transaction_id, "raw_query_masked": p.raw_query}
            for p in sorted(rejected, key=lambda p: p.received_at, reverse=True)[:50]]

        # Recent vs baseline conversion rate (deterministic)
        recent_cut = None
        if metrics:
            end = max(m.day for m in metrics)
            recent_cut = end - timedelta(days=self.t.recent_window_days - 1)
            base_cut = recent_cut - timedelta(days=self.t.baseline_window_days)
            rc = sum(m.clicks for m in metrics if m.day >= recent_cut)
            rv = sum(m.conversions for m in metrics if m.day >= recent_cut)
            bc = sum(m.clicks for m in metrics if base_cut <= m.day < recent_cut)
            bv = sum(m.conversions for m in metrics if base_cut <= m.day < recent_cut)
            rcvr, bcvr = (rv / rc if rc else 0.0), (bv / bc if bc else 0.0)
            metrics_out = {"recent_clicks": rc, "recent_conversions": rv, "recent_cvr_pct": round(rcvr * 100, 2),
                           "baseline_clicks": bc, "baseline_conversions": bv, "baseline_cvr_pct": round(bcvr * 100, 2),
                           "rejected_postbacks": len(rejected), "postbacks_total": len(pbs),
                           "rejected_by_error": dict(by_err)}
            if bcvr > 0 and bv >= self.t.min_baseline_conversions and (bcvr - rcvr) / bcvr * 100 >= self.t.cvr_drop_threshold_pct and not by_err:
                issues.append(Issue(code="CVR_DECLINE", category="Campaign anomaly requiring investigation",
                                    title="Conversion rate declined with no postback errors",
                                    description=f"CVR fell from {bcvr * 100:.2f}% (baseline) to {rcvr * 100:.2f}% (last {self.t.recent_window_days} days) while no advertiser postbacks were rejected - the gap is not explained by platform-side rejections.",
                                    severity="high"))
        else:
            metrics_out = {"rejected_postbacks": len(rejected), "postbacks_total": len(pbs)}

        scope = camp.external_id if camp else (f"advertiser {adv.external_id}" if adv else "all campaigns")
        if pub:
            scope += f" / {pub.external_id}"
        primary = _primary_issue(issues)
        if primary:
            summary = primary.description
        else:
            summary = (f"No platform-side reasons for missing conversions were found for {scope}: all {len(pbs)} advertiser postbacks were accepted."
                       if pbs else f"No advertiser postbacks have been received for {scope}, so there is no platform-side rejection to explain; check whether the advertiser fires postbacks at all.")
        if not camp and not pub and rejected:
            by_camp = Counter(p.campaign_ref for p in rejected)
            tables["rejected_by_campaign"] = [{"campaign_id": k, "rejected_postbacks": v, "top_error": Counter(p.error_code for p in rejected if p.campaign_ref == k).most_common(1)[0][0]}
                                              for k, v in by_camp.most_common()]
        return InvestigationResult(
            intent="ATTRIBUTION_INVESTIGATION", workflow="missing_conversions",
            title=f"Missing conversion investigation - {scope}", summary=summary,
            entities=self._entities(campaign_id=camp.id if camp else None, publisher_id=pub.id if pub else None,
                                    advertiser_id=adv.id if adv else (camp.advertiser_id if camp else None)),
            severity=max_severity(issues), confidence="high" if rejected else "medium",
            issue_category=primary.category if primary else "No platform-side issue detected",
            issues=issues, evidence=evidence, metrics=metrics_out, tables=tables,
            timestamps={"first_rejection_at": min((p.received_at for p in rejected), default=None),
                        "last_rejection_at": max((p.received_at for p in rejected), default=None)},
        )

    # ------------------------------------------------------------------ publisher postbacks
    def investigate_publisher_postbacks(self, publisher_ext: str | None = None) -> InvestigationResult:
        pub = self.repo.publisher_by_ext(publisher_ext) if publisher_ext else None
        if publisher_ext and not pub:
            return _not_found("publisher", publisher_ext)
        ppbs = self.repo.publisher_postbacks(publisher_id=pub.id if pub else None)
        failed = [p for p in ppbs if p.status != "success"]
        issues: list[Issue] = []
        evidence: list[Evidence] = []
        by_pub = defaultdict(lambda: {"total": 0, "failed": 0})
        for p in ppbs:
            by_pub[self.repo.pub_ext(p.publisher_id)]["total"] += 1
            if p.status != "success":
                by_pub[self.repo.pub_ext(p.publisher_id)]["failed"] += 1
        table = [{"publisher_id": k, "total": v["total"], "failed": v["failed"],
                  "success_rate_pct": round((v["total"] - v["failed"]) / v["total"] * 100, 2) if v["total"] else None}
                 for k, v in sorted(by_pub.items())]
        failing = [r for r in table if r["total"] and r["failed"] / r["total"] * 100 >= self.t.postback_failure_threshold_pct]
        for row in failing:
            fails = [p for p in failed if self.repo.pub_ext(p.publisher_id) == row["publisher_id"]]
            errs = Counter(p.error_message for p in fails)
            for p in fails[-3:]:
                evidence.append(Evidence(source="publisher_postbacks", reference=f"ppb:{p.id}", label=f"Failed publisher postback to {row['publisher_id']}",
                                         observed_at=p.sent_at, data={"http_status": p.http_status, "attempts": p.attempts, "error": p.error_message, "url_masked": p.url_masked}))
            issues.append(Issue(code="PUBLISHER_POSTBACK_FAILED", category="Publisher notification failure",
                                title=f"{row['publisher_id']}: {row['failed']} of {row['total']} publisher postbacks failed",
                                description=f"{row['failed']} of {row['total']} publisher postbacks to {row['publisher_id']} failed ({100 - (row['success_rate_pct'] or 0):.1f}% failure), first failure {fails[0].sent_at:%Y-%m-%d %H:%M} UTC. Top errors: " + "; ".join(f"{e} ({n}x)" for e, n in errs.most_common(2)) + ".",
                                severity="high", evidence_refs=[f"ppb:{p.id}" for p in fails[-3:]]))
        metrics = {"publisher_postbacks": len(ppbs), "failed": len(failed),
                   "success_rate_pct": round((len(ppbs) - len(failed)) / len(ppbs) * 100, 2) if ppbs else None}
        if pub:
            # Conversions that never reached the publisher because attribution failed upstream
            click_ids = {c.click_id for c in self.repo.clicks(publisher_id=pub.id)}
            upstream = [p for p in self.repo.postbacks(status="rejected")
                        if (p.click_id in click_ids) or any(v in click_ids for v in _vals(p.raw_query))]
            metrics["unattributed_upstream"] = len(upstream)
            if upstream:
                errs = Counter(p.error_code for p in upstream)
                for p in upstream[:3]:
                    evidence.append(self._apb_ev(p, f"Rejected advertiser postback for a {pub.external_id} click"))
                issues.append(Issue(code="MISSING_CLICK_ID" if errs.most_common(1)[0][0] == "missing_click_id" else "UNKNOWN_CLICK_ID",
                                    category="Upstream attribution failure",
                                    title=f"{len(upstream)} conversion(s) for {pub.external_id} clicks were never attributed",
                                    description=f"{len(upstream)} advertiser postback(s) for clicks sent by {pub.external_id} were rejected upstream (" + ", ".join(f"{k}: {v}" for k, v in errs.items()) + "), so no publisher postback could be fired for them.",
                                    severity="high", evidence_refs=[f"apb:{p.postback_ref}" for p in upstream[:5]]))
        primary = _primary_issue(issues)
        scope = pub.external_id if pub else "all publishers"
        summary = primary.description if primary else (f"Publisher postbacks for {scope} are healthy: {metrics['success_rate_pct']}% delivered successfully."
                                                        if ppbs else f"No publisher postbacks have been sent for {scope} yet (no attributed, approved conversions).")
        if pub and len(issues) > 1:
            summary = " ".join(i.description for i in issues[:2])
        return InvestigationResult(
            intent="POSTBACK_VALIDATION", workflow="publisher_postbacks",
            title=f"Publisher postback investigation - {scope}", summary=summary,
            entities=self._entities(publisher_id=pub.id if pub else None),
            severity=max_severity(issues), confidence="high", issue_category=primary.category if primary else "Healthy",
            issues=issues, evidence=evidence, metrics=metrics,
            tables={"publisher_delivery": table,
                    "recent_failures": [{"id": p.id, "publisher_id": self.repo.pub_ext(p.publisher_id), "sent_at": p.sent_at.isoformat(),
                                         "http_status": p.http_status, "attempts": p.attempts, "error": p.error_message} for p in failed[-25:][::-1]]},
        )

    # ------------------------------------------------------------------ duplicates
    def duplicate_scan(self) -> InvestigationResult:
        groups: dict[tuple, list[Conversion]] = defaultdict(list)
        for c in self.repo.conversions():
            if not c.transaction_id:
                continue
            scope = self._uniqueness_scope(c.advertiser_id)
            if scope == "none":
                continue
            key = {"advertiser": (c.advertiser_id,), "campaign": (c.campaign_id,), "global": ()}.get(scope, ()) + (c.transaction_id,)
            groups[(scope, *key)].append(c)
        dups = {k: v for k, v in groups.items() if len(v) > 1}
        rows, issues, evidence = [], [], []
        for k, convs in dups.items():
            txn = convs[0].transaction_id
            rows.append({"transaction_id": txn, "scope": k[0], "occurrences": len(convs),
                         "advertiser_id": self.repo.adv_ext(convs[0].advertiser_id),
                         "campaigns": ", ".join(sorted({self.repo.camp_ext(c.campaign_id) for c in convs})),
                         "click_ids": ", ".join(c.click_id or "-" for c in convs),
                         "conversion_ids": ", ".join(c.conversion_ref for c in convs),
                         "revenue_at_risk": f"{sum(Decimal(c.revenue) for c in convs[1:]):.2f}",
                         "payout_at_risk": f"{sum(Decimal(c.payout) for c in convs[1:]):.2f}"})
            for c in convs:
                evidence.append(self._conv_ev(c, f"{c.conversion_ref} uses transaction {txn}"))
            issues.append(Issue(code="DUPLICATE_TRANSACTION", category="Potential duplicate conversion",
                                title=f"Transaction {txn} appears {len(convs)} times",
                                description=f"Transaction {txn} ({self.repo.adv_ext(convs[0].advertiser_id)}) is attached to {len(convs)} conversions ({', '.join(c.conversion_ref for c in convs)}) for clicks {', '.join(c.click_id or '-' for c in convs)} within the '{k[0]}' scope.",
                                severity="high", evidence_refs=[f"conv:{c.conversion_ref}" for c in convs]))
        summary = (f"Found {len(dups)} transaction ID(s) duplicated within their configured uniqueness scope." if dups
                   else "No duplicate transaction IDs found within configured uniqueness scopes.")
        first = dups and next(iter(dups.values()))
        return InvestigationResult(
            intent="CONVERSION_RECONCILIATION", workflow="duplicate_scan", title="Duplicate transaction scan",
            summary=summary if not dups else f"{summary} {issues[0].description}",
            entities=self._entities(advertiser_id=first[0].advertiser_id, campaign_id=first[0].campaign_id, txn=first[0].transaction_id) if first else Entities(),
            severity=max_severity(issues), confidence="high", issue_category="Potential duplicate conversion" if dups else "No duplicates",
            issues=issues, evidence=evidence, tables={"duplicates": rows}, metrics={"duplicate_transactions": len(dups)},
        )

    # ------------------------------------------------------------------ failed postbacks list
    def failed_postbacks(self) -> InvestigationResult:
        rejected = self.repo.postbacks(status="rejected")
        by_err = Counter(p.error_code for p in rejected)
        pub_failed = self.repo.publisher_postbacks(status="failed")
        issues = []
        for code, n in by_err.most_common():
            pb_code = {"missing_click_id": "MISSING_CLICK_ID", "invalid_security_token": "INVALID_TOKEN", "unknown_click_id": "UNKNOWN_CLICK_ID"}.get(code, "POSTBACK_FAILURE_RATE")
            issues.append(Issue(code=pb_code, category="Advertiser postback rejected", title=f"{n} advertiser postback(s) rejected: {code}",
                                description=f"{n} advertiser postback(s) rejected with '{code}'.", severity="high" if n > 3 else "medium",
                                evidence_refs=[f"apb:{p.postback_ref}" for p in rejected if p.error_code == code][:5]))
        if pub_failed:
            issues.append(Issue(code="PUBLISHER_POSTBACK_FAILED", category="Publisher notification failure",
                                title=f"{len(pub_failed)} publisher postback(s) failed",
                                description=f"{len(pub_failed)} publisher postbacks failed, mostly to " + ", ".join(f"{self.repo.pub_ext(k)} ({v})" for k, v in Counter(p.publisher_id for p in pub_failed).most_common(2)) + ".",
                                severity="high"))
        return InvestigationResult(
            intent="POSTBACK_VALIDATION", workflow="failed_postbacks", title="Failed postback requests",
            summary=f"{len(rejected)} advertiser postbacks were rejected (" + ", ".join(f"{k}: {v}" for k, v in by_err.most_common()) + f") and {len(pub_failed)} publisher postbacks failed.",
            severity=max_severity(issues), confidence="high", issue_category="Postback failures" if issues else "Healthy", issues=issues,
            evidence=[self._apb_ev(p) for p in rejected[-5:]],
            metrics={"advertiser_rejected": len(rejected), "publisher_failed": len(pub_failed), "rejected_by_error": dict(by_err)},
            tables={"advertiser_rejected": [{"postback_ref": p.postback_ref, "received_at": p.received_at.isoformat(), "advertiser_id": self.repo.adv_ext(p.advertiser_id),
                                             "campaign_ref": p.campaign_ref, "error_code": p.error_code, "http_status": p.http_status, "raw_query_masked": p.raw_query}
                                            for p in rejected[::-1][:50]],
                    "publisher_failed": [{"id": p.id, "publisher_id": self.repo.pub_ext(p.publisher_id), "sent_at": p.sent_at.isoformat(),
                                          "http_status": p.http_status, "error": p.error_message} for p in pub_failed[::-1][:50]]},
        )


def _vals(raw: str) -> list[str]:
    return [v for _, v in parse_qsl(raw or "", keep_blank_values=True)]


_PRIORITY = ["MISSING_CLICK_ID", "UNKNOWN_CLICK_ID", "INVALID_TOKEN", "CONVERSION_BEFORE_CLICK", "CAMPAIGN_MISMATCH", "DUPLICATE_TRANSACTION",
             "MULTIPLE_CONVERSIONS", "ATTRIBUTION_WINDOW_EXCEEDED",
             "PUBLISHER_POSTBACK_FAILED", "REVENUE_MISMATCH", "DELAYED_POSTBACK", "CVR_DECLINE", "PUBLISHER_POSTBACK_NOT_SENT",
             "PUBLISHER_NOT_ASSIGNED", "REPORTING_GAP", "POSTBACK_FAILURE_RATE", "CONVERSION_REJECTED", "NO_POSTBACK",
             "CLICK_NOT_FOUND", "REJECTED_RETRY", "CONVERSION_WITHOUT_POSTBACK", "CONVERSION_PENDING"]


def _primary_issue(issues: list[Issue]) -> Issue | None:
    if not issues:
        return None
    return sorted(issues, key=lambda i: _PRIORITY.index(i.code) if i.code in _PRIORITY else 99)[0]


def _not_found(kind: str, ident: str) -> InvestigationResult:
    return InvestigationResult(intent="ATTRIBUTION_INVESTIGATION", workflow="lookup", title=f"{kind.title()} {ident} not found",
                               summary=f"No {kind} with ID {ident} exists for your tenant.", severity="info", confidence="high",
                               issue_category="Data not found")


primary_issue = _primary_issue
