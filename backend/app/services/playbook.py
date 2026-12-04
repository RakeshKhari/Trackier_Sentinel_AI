"""Deterministic diagnostic knowledge base used in DEMO mode (and as grounding for Claude).

Each issue code maps to *hypotheses* (never confirmed facts), alternative explanations, the evidence
that would confirm/refute them, and recommended next actions.
"""
from __future__ import annotations

PLAYBOOK: dict[str, dict] = {
    "MISSING_CLICK_ID": {
        "causes": [("The advertiser postback URL maps the click ID to the wrong parameter or macro (macro mapping error).", "high"),
                   ("The advertiser's integration stopped propagating the click ID received on the landing page.", "medium")],
        "alternatives": ["The advertiser intentionally changed its postback template without notifying the network.",
                         "A redirect or app-store hop dropped the click ID before it reached the advertiser."],
        "missing": ["The advertiser's currently configured postback URL template.", "Advertiser-side integration/change logs."],
        "actions": ["Verify the advertiser postback URL and confirm which parameter carries the click ID.",
                    "Verify click ID macro mapping against the integration profile in Postback Validator.",
                    "Inspect actual request parameters of rejected postbacks (masked raw query in evidence).",
                    "Check advertiser integration logs for template changes around the first failure time.",
                    "After the fix, ask the advertiser to re-fire affected postbacks so conversions can be attributed."],
    },
    "UNKNOWN_CLICK_ID": {
        "causes": [("The postback references a click ID that was never recorded by the platform (e.g. stale, test, or foreign click ID).", "medium"),
                   ("The advertiser is passing its own internal identifier instead of the network click ID.", "medium")],
        "alternatives": ["The click is older than the data retention/attribution window available here.",
                         "The click belongs to a different tenant or tracking domain."],
        "missing": ["Tracking-link logs for the referenced click ID.", "Advertiser confirmation of which value they store as click ID."],
        "actions": ["Search tracking/redirect logs for the referenced click ID.",
                    "Confirm with the advertiser which value they persist from the tracking link.",
                    "Check whether the click predates the attribution window."],
    },
    "CLICK_NOT_FOUND": {
        "causes": [("The click ID does not exist in the available click dataset for this tenant.", "medium")],
        "alternatives": ["The ID was mistyped.", "The click is outside the loaded data window."],
        "missing": ["Original tracking link / redirect logs."],
        "actions": ["Double-check the click ID.", "Search redirect logs for the click.", "Widen the date range of the dataset."],
    },
    "CAMPAIGN_MISMATCH": {
        "causes": [("The advertiser's offer-ID mapping is wrong, so postbacks reference a different campaign than the click.", "high"),
                   ("The user clicked one offer but converted on a sibling offer of the same advertiser (cross-offer conversion).", "medium")],
        "alternatives": ["The user clicked one campaign but converted on a sibling offer of the same advertiser.",
                         "Campaign IDs were swapped in the advertiser's postback configuration."],
        "missing": ["Advertiser offer-to-campaign mapping table."],
        "actions": ["Compare the offer/campaign parameter in the postback with the click's campaign.",
                    "Review the advertiser's offer ID mapping for both campaigns.",
                    "Decide (business rule) whether cross-offer conversions should be attributed or rejected."],
    },
    "PUBLISHER_NOT_ASSIGNED": {
        "causes": [("The publisher is not assigned to the campaign the click belongs to.", "medium")],
        "alternatives": ["Assignment was removed after the click occurred."],
        "missing": ["Assignment change history."],
        "actions": ["Verify publisher assignment for the campaign.", "Check assignment audit history."],
    },
    "NO_POSTBACK": {
        "causes": [("No conversion has happened for this click yet (most clicks do not convert).", "medium"),
                   ("The advertiser did not fire a postback for a conversion that occurred.", "low")],
        "alternatives": ["The postback was sent to a wrong endpoint and never reached the platform."],
        "missing": ["Advertiser-side conversion record for this click."],
        "actions": ["Ask the advertiser whether a conversion exists for this click ID.",
                    "Check endpoint/access logs for postback attempts that failed before processing."],
    },
    "INVALID_TOKEN": {
        "causes": [("The advertiser is sending an outdated token after a rotation that was not applied on their side.", "high"),
                   ("A single sender or environment (e.g. a staging server or one offer's template) uses a wrong token while production is correct.", "medium")],
        "alternatives": ["The token was rotated on the platform but not shared with the advertiser.",
                         "A different advertiser's token was configured in this integration."],
        "missing": ["Token rotation history (values must never be shared in clear text)."],
        "actions": ["Confirm token rotation history for the advertiser.",
                    "Securely re-share the current token with the advertiser.",
                    "Ask the advertiser to re-fire rejected postbacks after updating the token."],
    },
    "DUPLICATE_TRANSACTION": {
        "causes": [("The advertiser re-used the same transaction/order ID for multiple postbacks.", "high"),
                   ("Duplicate suppression is not enforced for this advertiser's uniqueness scope.", "medium"),
                   ("Advertiser retry logic re-sent the same conversion for the same click.", "low")],
        "alternatives": ["Legitimate multi-event goals sharing an order ID (should use distinct goals).",
                         "Advertiser retry logic re-sent the same conversion."],
        "missing": ["Advertiser's order system record for the transaction ID."],
        "actions": ["Confirm with the advertiser whether the transaction represents one or multiple purchases.",
                    "Review the transaction-ID uniqueness scope configured for the advertiser.",
                    "Hold or reject the duplicate conversion pending confirmation; do not auto-delete."],
    },
    "REVENUE_MISMATCH": {
        "causes": [("The campaign's revenue model is misconfigured: it books a fixed default instead of the advertiser-reported amount.", "high"),
                   ("The advertiser sent a non-standard amount for this order (one-off); the fixed-revenue campaign booked its contractual default.", "medium")],
        "alternatives": ["Currency conversion or rounding differences.", "An approved revenue cap/override applies."],
        "missing": ["Campaign revenue model configuration (fixed vs dynamic)."],
        "actions": ["Check whether the campaign revenue is fixed or should use the postback amount.",
                    "Confirm currency handling.", "Include the difference in the reconciliation report for finance review."],
    },
    "DELAYED_POSTBACK": {
        "causes": [("The advertiser batches or queues postbacks and routinely delivers them late.", "medium"),
                   ("A one-off delay (manual approval or a retried delivery) - not the advertiser's normal behaviour.", "medium")],
        "alternatives": ["Conversion required manual advertiser approval before firing.",
                         "Platform endpoint was temporarily unavailable and the advertiser retried later."],
        "missing": ["Advertiser delivery/retry logs."],
        "actions": ["Confirm the advertiser's postback delivery schedule.",
                    "Check platform endpoint availability around the conversion time.",
                    "Verify the conversion still falls inside the attribution window."],
    },
    "PUBLISHER_POSTBACK_FAILED": {
        "causes": [("The publisher's postback endpoint is failing (HTTP 5xx / timeouts).", "high"),
                   ("The publisher endpoint rate-limits or blocks the platform's egress IPs.", "low"),
                   ("A platform-side delivery problem (sender, DNS, egress) affecting several publishers.", "low")],
        "alternatives": ["Publisher endpoint is rate-limiting or blocking platform IPs.",
                         "Publisher postback URL was changed and now points to an invalid endpoint."],
        "missing": ["Publisher-side endpoint logs.", "Network path checks from the platform's egress IPs."],
        "actions": ["Notify the publisher with the failed delivery timestamps and HTTP statuses.",
                    "Verify the publisher postback URL template (Postback Validator - publisher profile).",
                    "Re-queue failed notifications once the endpoint recovers (requires authorization)."],
    },
    "PUBLISHER_POSTBACK_NOT_SENT": {
        "causes": [("No publisher postback is configured or the trigger did not fire for this conversion.", "medium")],
        "alternatives": ["Publisher notifications are only sent on approval and the conversion is pending."],
        "missing": ["Publisher postback configuration for the campaign."],
        "actions": ["Check publisher postback configuration and trigger conditions."],
    },
    "CONVERSION_REJECTED": {
        "causes": [("The conversion was rejected by business rules or the advertiser.", "medium")],
        "alternatives": ["Fraud/quality review rejection."],
        "missing": ["Rejection reason from the advertiser."],
        "actions": ["Review the rejection reason with the advertiser."],
    },
    "CONVERSION_PENDING": {
        "causes": [("The conversion is awaiting advertiser approval.", "high")],
        "alternatives": [],
        "missing": ["Expected approval SLA for the advertiser."],
        "actions": ["Wait for approval or follow up with the advertiser if beyond SLA."],
    },
    "REPORTING_GAP": {
        "causes": [("The reporting roll-up has not processed the conversion's day.", "medium")],
        "alternatives": ["Reporting job failure."],
        "missing": ["Reporting job logs."],
        "actions": ["Re-run the reporting aggregation for the affected day."],
    },
    "CVR_DECLINE": {
        "causes": [("An advertiser-side change (funnel, landing page or postbacks no longer being sent) reduced recorded conversions across all traffic sources.", "medium"),
                   ("A traffic mix or traffic-quality shift from specific publishers lowered the conversion rate.", "medium"),
                   ("Platform-side postback rejections are discarding conversions the advertiser did send.", "medium")],
        "alternatives": ["Advertiser-side landing page/app issue reduced real conversions.",
                         "Advertiser stopped firing postbacks (no errors would be visible on the platform).",
                         "Seasonality or a deliberate campaign change (budget cap, geo change)."],
        "missing": ["Advertiser-side conversion counts for the same period.", "Landing page / app release history."],
        "actions": ["Compare advertiser-reported conversions for the same days (run Conversion Reconciliation).",
                    "Check whether any advertiser postbacks were rejected in the decline window.",
                    "Ask the advertiser about landing page, app or funnel changes on the first decline day."],
    },
    "POSTBACK_FAILURE_RATE": {
        "causes": [("An integration endpoint is failing for a subset of events.", "medium")],
        "alternatives": ["Transient network errors."],
        "missing": ["Endpoint logs."],
        "actions": ["Inspect failed postbacks and group by error code."],
    },
    "TRAFFIC_ANOMALY": {
        "causes": [("Automated or non-human traffic from a concentrated source.", "medium")],
        "alternatives": ["A legitimate promotion (newsletter, push) produced a burst from a narrow audience.",
                         "A proxy/VPN provider or corporate NAT concentrates many users behind few IPs."],
        "missing": ["Publisher's traffic source breakdown.", "Post-click engagement data."],
        "actions": ["Request the traffic source and placement from the publisher.",
                    "Review post-click engagement and conversion quality for the affected window.",
                    "Consider temporary caps while investigating - do not label the publisher fraudulent on one signal."],
    },
    "CONVERSION_BEFORE_CLICK": {
        "causes": [("The advertiser reports conversion time in a non-UTC timezone or with a skewed clock.", "medium"),
                   ("The postback was attributed to the wrong (later) click of the same user.", "medium")],
        "alternatives": ["Click injection: a click fired after the user had already converted."],
        "missing": ["The timezone the advertiser uses for conversion timestamps.", "Other clicks for the same user/device."],
        "actions": ["Confirm the advertiser's timestamp timezone.", "Check whether other conversions from this advertiser show a constant offset.",
                    "Review the publisher's traffic for click injection if the offset is not constant."],
    },
    "ATTRIBUTION_WINDOW_EXCEEDED": {
        "causes": [("The conversion happened after the configured attribution window and should not be credited to this click.", "high")],
        "alternatives": ["The advertiser uses a longer contractual window than the platform configuration."],
        "missing": ["The contractual attribution window for this offer."],
        "actions": ["Confirm the contractual window with the advertiser.", "Decide whether the conversion should be rejected or the window updated."],
    },
    "MULTIPLE_CONVERSIONS": {
        "causes": [("The advertiser fired several postbacks for the same goal on one click (retries or re-used order flow).", "medium")],
        "alternatives": ["Legitimate repeat purchases that should use distinct goals."],
        "missing": ["Advertiser order records for each transaction."],
        "actions": ["Check whether multi-conversion per click is allowed for this goal.", "Configure distinct goals for repeat events."],
    },
    "REJECTED_RETRY": {
        "causes": [("A redundant postback from the advertiser lacked the click ID; the original postback already attributed the conversion.", "medium")],
        "alternatives": [],
        "missing": [],
        "actions": ["No attribution impact; ask the advertiser to stop sending duplicate postbacks from the secondary system."],
    },
    "OBSERVED_PARAM_DROPPED": {
        "causes": [("The advertiser changed the live postback configuration for this offer and no longer sends the parameter.", "high"),
                   ("Only a subset of the advertiser's traffic (one server, app version or region) uses a different template.", "medium")],
        "alternatives": ["The template under review is not the one the advertiser actually uses."],
        "missing": ["The advertiser's live postback template and its change history."],
        "actions": ["Ask the advertiser for the live template of the affected campaign.", "Compare it with the validated template and restore the parameter."],
    },
    "OBSERVED_NEW_PARAM": {
        "causes": [("A new parameter in live postbacks is carrying a value the template expects under another name.", "medium")],
        "alternatives": ["The advertiser added an informational parameter that does not affect attribution."],
        "missing": ["What value the new parameter carries."],
        "actions": ["Inspect masked raw queries of recent postbacks to see what the new parameter carries."],
    },
    "SWAPPED_MACROS": {
        "causes": [("Two fields' macros were swapped when the postback template was built.", "high")],
        "alternatives": ["The profile's field definitions are wrong for this integration."],
        "missing": ["The integration documentation for this advertiser."],
        "actions": ["Swap the macros back as suggested and re-validate."],
    },
    "PLACEHOLDER_SECRET": {
        "causes": [("The template still contains a placeholder instead of the real security token.", "high")],
        "alternatives": [],
        "missing": [],
        "actions": ["Replace the placeholder with the real token via a secure channel and re-validate."],
    },
    "SUSPICIOUS_MAPPING": {
        "causes": [("A parameter is mapped to a macro that does not match the integration profile (e.g. click ID mapped to a sub-parameter macro).", "high")],
        "alternatives": ["The integration profile is outdated and the advertiser uses a newer, valid macro."],
        "missing": ["The advertiser's integration documentation for this offer."],
        "actions": ["Compare the parameter mapping with the selected integration profile.",
                    "Apply the suggested corrected URL after confirming with the advertiser."],
    },
    "MISSING_REQUIRED": {
        "causes": [("The postback template omits a parameter required by the integration profile.", "high")],
        "alternatives": ["A different integration profile applies to this advertiser."],
        "missing": ["Confirmation of which integration profile the advertiser uses."],
        "actions": ["Add the missing parameters shown in the validation report.", "Re-validate before sharing the URL with the advertiser."],
    },
    "WRONG_PARAMETER_NAME": {
        "causes": [("The correct macro is sent under an unexpected parameter name, so the receiver cannot read it.", "high")],
        "alternatives": [],
        "missing": [],
        "actions": ["Rename the parameter to the name expected by the integration profile."],
    },
    "RECONCILIATION_GAP": {
        "causes": [("Advertiser-reported conversions were not attributed on the platform; the reason buckets show which tracking step failed.", "medium")],
        "alternatives": ["Timing differences between report cut-offs.", "Legitimate rejections or pending approvals."],
        "missing": ["Advertiser report cut-off time and timezone."],
        "actions": ["Work through the largest reason bucket first (open its rows in the discrepancy report).",
                    "Share the downloadable reconciliation report with the advertiser and finance."],
    },
    "QA_FAILURE": {
        "causes": [("See the per-test classification; failures are triaged by deterministic rules first.", "medium")],
        "alternatives": [],
        "missing": ["Screenshots and browser logs attached to each failed test."],
        "actions": ["Open the failed test details in QA Release Guardian.", "Re-run the suite after fixing environment issues."],
    },
}


# Evidence rules: how deterministic correlations shift each competing hypothesis (demo-mode reasoning).
# (cause_index, correlation_id_prefix, data_key, op, value, delta, reason)
EVIDENCE_RULES: dict[str, list[tuple[int, str, str, str, object, int, str]]] = {
    "MISSING_CLICK_ID": [
        (0, "corr:changepoint", "params_added", "nonempty", None, 1, "a new parameter appeared at the change point"),
        (0, "corr:rawvalue", "matched", "gt", 0, 1, "the new parameter carries real click IDs"),
        (1, "corr:rawvalue", "matched", "gt", 0, -1, "the click ID is still propagated, only under the wrong parameter"),
    ],
    "INVALID_TOKEN": [
        (0, "corr:token", "pattern", "eq", "persistent", 1, "no valid postback followed the first failure"),
        (0, "corr:token", "pattern", "eq", "isolated", -1, "valid postbacks continued afterwards, so the token was not rotated away"),
        (1, "corr:token", "pattern", "eq", "isolated", 1, "valid postbacks continued afterwards from the same advertiser"),
    ],
    "PUBLISHER_POSTBACK_FAILED": [
        (0, "corr:delivery", "outage", "eq", True, 1, "every delivery since the first failure failed"),
        (0, "corr:peers", "isolated", "eq", True, 1, "other publishers' endpoints were healthy in the same period"),
        (2, "corr:peers", "isolated", "eq", True, -2, "other publishers received postbacks normally"),
        (2, "corr:peers", "isolated", "eq", False, 1, "other publishers are failing too"),
    ],
    "DUPLICATE_TRANSACTION": [
        (0, "corr:duplicate", "same_click", "eq", False, 1, "the duplicates belong to different clicks"),
        (2, "corr:duplicate", "same_click", "eq", False, -1, "a retry would repeat the same click"),
        (2, "corr:duplicate", "same_click", "eq", True, 2, "the duplicates share one click"),
    ],
    "REVENUE_MISMATCH": [
        (0, "corr:revenue", "systematic", "eq", True, 1, "most conversions of the campaign mismatch"),
        (0, "corr:revenue", "systematic", "eq", False, -1, "other conversions of the campaign match"),
        (1, "corr:revenue", "systematic", "eq", False, 1, "the mismatch is an outlier within the campaign"),
    ],
    "DELAYED_POSTBACK": [
        (1, "corr:delay", "outlier", "eq", True, 1, "the advertiser's median delay is minutes"),
        (0, "corr:delay", "outlier", "eq", True, -1, "late delivery is rare for this advertiser"),
        (0, "corr:delay", "outlier", "eq", False, 1, "late delivery is common for this advertiser"),
    ],
    "CAMPAIGN_MISMATCH": [
        (1, "corr:campaignmap", "one_off", "eq", True, 1, "it happened once and between sibling offers"),
        (0, "corr:campaignmap", "one_off", "eq", True, -1, "a broken mapping would recur"),
        (0, "corr:campaignmap", "one_off", "eq", False, 1, "it recurs"),
    ],
    "CVR_DECLINE": [
        (0, "corr:pubbreadth", "broad", "eq", True, 1, "the decline is uniform across publishers"),
        (1, "corr:pubbreadth", "broad", "eq", True, -1, "no single publisher explains it"),
        (1, "corr:pubbreadth", "broad", "eq", False, 1, "the decline is concentrated in specific publishers"),
        (0, "corr:rejections", "rejected_recent", "eq", 0, 1, "the platform rejected nothing it received"),
        (2, "corr:rejections", "rejected_recent", "eq", 0, -2, "no postbacks were rejected in the window"),
        (2, "corr:rejections", "rejected_recent", "gt", 0, 2, "postbacks were rejected in the window"),
    ],
}


# Root causes that can never be directly observed from platform data are capped, however strong the correlations:
# e.g. a CVR decline with no rejections cannot distinguish "funnel broke" from "advertiser stopped sending postbacks"
# without advertiser-side data.
MAX_CONFIDENCE: dict[str, str] = {"CVR_DECLINE": "medium", "UNKNOWN_CLICK_ID": "medium", "TRAFFIC_ANOMALY": "medium",
                                  "NO_POSTBACK": "low", "CLICK_NOT_FOUND": "medium", "RECONCILIATION_GAP": "medium"}


def playbook(code: str) -> dict:
    return PLAYBOOK.get(code, {"causes": [], "alternatives": [], "missing": [], "actions": []})
