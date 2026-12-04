"""Conversion Reconciliation - deterministic matching of advertiser vs platform conversion datasets.

Monetary comparisons use Decimal. Differences are categorised with evidence; nothing is
auto-classified as an application defect.
"""
from __future__ import annotations

import csv
import io
import random
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenant_settings import TenantThresholds
from app.models.entities import AdvertiserPostback, Click, Conversion
from app.repositories.tracking import TrackingRepository

ADV_REQUIRED = {"transaction_id", "revenue"}
ADV_OPTIONAL = {"click_id", "campaign_id", "publisher_id", "status", "payout", "currency", "conversion_time"}
PLAT_REQUIRED = {"transaction_id", "status", "revenue"}
PLAT_OPTIONAL = {"conversion_id", "click_id", "campaign_id", "publisher_id", "advertiser_id", "payout", "currency", "conversion_time", "recorded_at"}
VALID_STATUS = {"approved", "pending", "rejected"}

BUCKET_LABELS = {
    "missing_click_id": "Missing click ID",
    "unmatched_click_id": "Unmatched click ID",
    "postback_rejected_auth": "Postback rejected (invalid token)",
    "rejected": "Rejected conversion",
    "pending": "Pending conversion",
    "unmatched_transaction": "Unmatched transaction (no postback received)",
    "unknown": "Unknown reason",
}
FINDING_LABELS = {
    "duplicate_transaction": "Duplicate transaction ID",
    "revenue_mismatch": "Revenue mismatch",
    "payout_mismatch": "Payout mismatch",
    "status_mismatch": "Status mismatch",
    "publisher_mismatch": "Publisher attribution mismatch",
    "campaign_mismatch": "Campaign attribution mismatch",
    "delayed": "Delayed conversion",
    "platform_only": "Platform conversion not in advertiser report",
}


class CSVValidationError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class ReconciliationItem(BaseModel):
    transaction_id: str
    category: str  # bucket or finding key
    label: str
    kind: str  # discrepancy | finding
    advertiser: dict | None = None
    platform: dict | None = None
    detail: str


class ReconciliationResult(BaseModel):
    summary: dict
    items: list[ReconciliationItem]


MAX_MONEY_EXPONENT = 12  # values beyond 10^12 are not plausible conversion amounts


def _dec(v: str | None, field: str, row_no: int, errors: list[str]) -> Decimal | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        raw = str(v).strip()
        if len(raw) > 40:
            raise InvalidOperation
        d = Decimal(raw)
        if not d.is_finite() or abs(d.adjusted()) > MAX_MONEY_EXPONENT:
            raise InvalidOperation
        return d.quantize(Decimal("0.0001"))
    except InvalidOperation:
        errors.append(f"Row {row_no}: '{field}' is not a valid decimal ({str(v)[:30]!r}).")
        return None


def _dt(v: str | None, field: str, row_no: int, errors: list[str]) -> datetime | None:
    if not v or not str(v).strip():
        return None
    try:
        dt = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt  # convert offsets to UTC, never drop them
    except ValueError:
        errors.append(f"Row {row_no}: '{field}' is not an ISO-8601 timestamp ({str(v)[:30]!r}).")
        return None


def parse_csv(content: bytes, kind: str, max_rows: int) -> list[dict]:
    """Parse + validate an untrusted CSV file. Raises CSVValidationError with readable messages."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CSVValidationError(["File is not valid UTF-8 text."]) from None
    if "\x00" in text:
        raise CSVValidationError(["File contains binary data."])
    csv.field_size_limit(64 * 1024)
    reader = csv.DictReader(io.StringIO(text, newline=""))
    try:
        fieldnames = reader.fieldnames
    except csv.Error as exc:
        raise CSVValidationError([f"Malformed CSV header: {exc}"]) from None
    if not fieldnames:
        raise CSVValidationError(["CSV has no header row."])
    normalised = [h.strip().lower() for h in fieldnames if h]
    dupes = sorted({h for h in normalised if normalised.count(h) > 1})
    if dupes:
        raise CSVValidationError([f"Duplicate column(s) (case-insensitive): {', '.join(dupes)}."])
    headers = set(normalised)
    required = ADV_REQUIRED if kind == "advertiser" else PLAT_REQUIRED
    allowed = required | (ADV_OPTIONAL if kind == "advertiser" else PLAT_OPTIONAL)
    missing = required - headers
    if missing:
        raise CSVValidationError([f"Missing required column(s): {', '.join(sorted(missing))}. Required: {', '.join(sorted(required))}."])
    rows: list[dict] = []
    errors: list[str] = []
    rows_iter = iter(enumerate(reader, start=2))
    while True:
        try:
            i, raw = next(rows_iter)
        except StopIteration:
            break
        except csv.Error as exc:
            raise CSVValidationError([f"Malformed CSV near line {reader.line_num}: {exc}"]) from None
        if i - 1 > max_rows:
            raise CSVValidationError([f"Too many rows (limit {max_rows})."])
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k and (k.strip().lower() in allowed)}
        if not any(r.values()):
            continue
        txn = r.get("transaction_id", "")
        if not txn:
            errors.append(f"Row {i}: transaction_id is empty.")
        if len(txn) > 128:
            errors.append(f"Row {i}: transaction_id too long.")
        status = r.get("status", "").lower()
        if status and status not in VALID_STATUS:
            errors.append(f"Row {i}: status '{status[:20]}' must be one of approved/pending/rejected.")
        row = {
            "row": i, "transaction_id": txn[:128], "click_id": (r.get("click_id") or None),
            "campaign_id": (r.get("campaign_id") or "").upper() or None, "publisher_id": (r.get("publisher_id") or "").upper() or None,
            "status": status or None, "revenue": _dec(r.get("revenue"), "revenue", i, errors), "payout": _dec(r.get("payout"), "payout", i, errors),
            "conversion_time": _dt(r.get("conversion_time"), "conversion_time", i, errors),
            "recorded_at": _dt(r.get("recorded_at"), "recorded_at", i, errors), "conversion_id": r.get("conversion_id") or None,
        }
        if row["revenue"] is None and "revenue" in required and not any(e.startswith(f"Row {i}: 'revenue'") for e in errors):
            errors.append(f"Row {i}: revenue is empty.")
        rows.append(row)
        if len(errors) >= 25:
            break
    if errors:
        raise CSVValidationError(errors[:25])
    if not rows:
        raise CSVValidationError(["CSV contains no data rows."])
    return rows


def _pub(r: dict) -> dict:
    return {k: (str(v) if isinstance(v, (Decimal, datetime)) else v) for k, v in r.items() if k != "row"}


def reconcile(adv_rows: list[dict], plat_rows: list[dict], repo: TrackingRepository, t: TenantThresholds) -> ReconciliationResult:
    tol = Decimal(str(t.revenue_tolerance))
    window = timedelta(hours=t.postback_delay_window_hours)
    items: list[ReconciliationItem] = []
    plat_by_txn: dict[str, list[dict]] = defaultdict(list)
    for r in plat_rows:
        plat_by_txn[r["transaction_id"]].append(r)
    adv_by_txn: dict[str, list[dict]] = defaultdict(list)
    for r in adv_rows:
        adv_by_txn[r["transaction_id"]].append(r)

    # Platform-side evidence (tenant-scoped, read-only) used to explain unmatched rows
    unmatched_txns = [x for x in adv_by_txn if x not in plat_by_txn]
    pb_by_txn: dict[str, AdvertiserPostback] = {}
    for i in range(0, len(unmatched_txns), 500):
        for p in repo.db.scalars(select(AdvertiserPostback).where(AdvertiserPostback.tenant_id == repo.tenant_id,
                                                                  AdvertiserPostback.transaction_id.in_(unmatched_txns[i:i + 500]))):
            pb_by_txn.setdefault(p.transaction_id, p)
    known_clicks = repo.click_exists_many({r["click_id"] for r in adv_rows if r.get("click_id")})

    buckets: Counter = Counter()
    findings: Counter = Counter()
    matched_approved = 0
    rev_diff_total = Decimal("0")
    payout_diff_total = Decimal("0")

    for txn, arows in adv_by_txn.items():
        a = arows[0]
        if len(arows) > 1:
            findings["duplicate_transaction"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="duplicate_transaction", label=FINDING_LABELS["duplicate_transaction"], kind="finding",
                                            advertiser=_pub(a), detail=f"Transaction appears {len(arows)} times in the advertiser report."))
        prows = plat_by_txn.get(txn)
        if not prows:
            pb = pb_by_txn.get(txn)
            if pb and pb.error_code == "missing_click_id":
                b, why = "missing_click_id", f"Advertiser postback {pb.postback_ref} for this transaction was rejected: click ID missing."
            elif pb and pb.error_code == "unknown_click_id":
                b, why = "unmatched_click_id", f"Postback {pb.postback_ref} referenced unknown click {pb.click_id}."
            elif pb and pb.error_code == "invalid_security_token":
                b, why = "postback_rejected_auth", f"Postback {pb.postback_ref} was rejected for an invalid security token."
            elif not a.get("click_id"):
                b, why = "unknown", "No platform conversion, no postback on record and no click ID in the advertiser row."
            elif a["click_id"] not in known_clicks:
                b, why = "unmatched_click_id", f"Click ID {a['click_id']} does not exist in the platform click dataset."
            else:
                b, why = "unmatched_transaction", f"Click {a['click_id']} exists but no postback for this transaction was ever received."
            buckets[b] += 1
            items.append(ReconciliationItem(transaction_id=txn, category=b, label=BUCKET_LABELS[b], kind="discrepancy", advertiser=_pub(a), detail=why))
            continue
        rank = {"approved": 0, "pending": 1, "rejected": 2}
        p = sorted(prows, key=lambda r: rank.get((r.get("status") or "").lower(), 3))[0]  # an approved row wins over duplicates
        if len(prows) > 1:
            findings["duplicate_transaction"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="duplicate_transaction", label=FINDING_LABELS["duplicate_transaction"], kind="finding",
                                            advertiser=_pub(a), platform=_pub(p),
                                            detail=f"Platform holds {len(prows)} conversions ({', '.join(r.get('conversion_id') or '?' for r in prows)}) for one advertiser transaction."))
        pstatus = (p.get("status") or "").lower()
        if pstatus == "approved":
            matched_approved += 1
        elif pstatus in ("rejected", "pending"):
            buckets[pstatus] += 1
            items.append(ReconciliationItem(transaction_id=txn, category=pstatus, label=BUCKET_LABELS[pstatus], kind="discrepancy", advertiser=_pub(a), platform=_pub(p),
                                            detail=f"Platform status is {pstatus}; advertiser status is {a.get('status') or 'not provided'}."))
        else:
            buckets["unknown"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="unknown", label=BUCKET_LABELS["unknown"], kind="discrepancy", advertiser=_pub(a), platform=_pub(p),
                                            detail="Platform row has no conversion status."))
        if a.get("revenue") is not None and p.get("revenue") is not None and abs(a["revenue"] - p["revenue"]) > tol:
            diff = a["revenue"] - p["revenue"]
            rev_diff_total += diff
            findings["revenue_mismatch"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="revenue_mismatch", label=FINDING_LABELS["revenue_mismatch"], kind="finding",
                                            advertiser=_pub(a), platform=_pub(p), detail=f"Advertiser {a['revenue']:.2f} vs platform {p['revenue']:.2f} (diff {diff:+.2f})."))
        if a.get("payout") is not None and p.get("payout") is not None and abs(a["payout"] - p["payout"]) > tol:
            diff = a["payout"] - p["payout"]
            payout_diff_total += diff
            findings["payout_mismatch"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="payout_mismatch", label=FINDING_LABELS["payout_mismatch"], kind="finding",
                                            advertiser=_pub(a), platform=_pub(p), detail=f"Advertiser payout {a['payout']:.2f} vs platform {p['payout']:.2f} (diff {diff:+.2f})."))
        if a.get("status") and pstatus and a["status"] != pstatus:
            findings["status_mismatch"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="status_mismatch", label=FINDING_LABELS["status_mismatch"], kind="finding",
                                            advertiser=_pub(a), platform=_pub(p), detail=f"Advertiser '{a['status']}' vs platform '{pstatus}'."))
        if a.get("publisher_id") and p.get("publisher_id") and a["publisher_id"] != p["publisher_id"]:
            findings["publisher_mismatch"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="publisher_mismatch", label=FINDING_LABELS["publisher_mismatch"], kind="finding",
                                            advertiser=_pub(a), platform=_pub(p), detail=f"Advertiser attributes to {a['publisher_id']}, platform to {p['publisher_id']}."))
        if a.get("campaign_id") and p.get("campaign_id") and a["campaign_id"] != p["campaign_id"]:
            findings["campaign_mismatch"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="campaign_mismatch", label=FINDING_LABELS["campaign_mismatch"], kind="finding",
                                            advertiser=_pub(a), platform=_pub(p), detail=f"Advertiser campaign {a['campaign_id']} vs platform {p['campaign_id']}."))
        conv_t = a.get("conversion_time") or p.get("conversion_time")
        if conv_t and p.get("recorded_at") and p["recorded_at"] - conv_t > window:
            hrs = (p["recorded_at"] - conv_t).total_seconds() / 3600
            findings["delayed"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="delayed", label=FINDING_LABELS["delayed"], kind="finding",
                                            advertiser=_pub(a), platform=_pub(p), detail=f"Recorded {hrs:.1f}h after conversion (window {t.postback_delay_window_hours:g}h)."))

    for txn, prows in plat_by_txn.items():
        if txn not in adv_by_txn:
            findings["platform_only"] += 1
            items.append(ReconciliationItem(transaction_id=txn, category="platform_only", label=FINDING_LABELS["platform_only"], kind="finding",
                                            platform=_pub(prows[0]), detail="Platform conversion has no matching advertiser row."))

    adv_unique = len(adv_by_txn)
    discrepancy = adv_unique - matched_approved
    if sum(buckets.values()) != discrepancy:  # invariant: every discrepancy unit has exactly one reason
        raise RuntimeError("reconciliation bucket accounting mismatch")
    summary = {
        "advertiser_rows": len(adv_rows), "advertiser_unique_transactions": adv_unique,
        "platform_rows": len(plat_rows), "platform_unique_transactions": len(plat_by_txn),
        "platform_approved_rows": sum(1 for r in plat_rows if (r.get("status") or "") == "approved"),
        "matched_approved": matched_approved, "discrepancy": discrepancy,
        "discrepancy_pct": round(discrepancy / adv_unique * 100, 2) if adv_unique else 0.0,
        "breakdown": [{"key": k, "label": BUCKET_LABELS[k], "count": buckets.get(k, 0)} for k in BUCKET_LABELS],
        "findings": [{"key": k, "label": FINDING_LABELS[k], "count": findings.get(k, 0)} for k in FINDING_LABELS],
        "revenue_difference_total": f"{rev_diff_total:.2f}", "payout_difference_total": f"{payout_diff_total:.2f}",
        "advertiser_revenue_total": f"{sum((r['revenue'] or Decimal(0)) for r in adv_rows):.2f}",
        "platform_revenue_total": f"{sum((r['revenue'] or Decimal(0)) for r in plat_rows if r.get('status') != 'rejected'):.2f}",
        "note": "Discrepancy = advertiser unique transactions - matched approved platform conversions; every unit is assigned exactly one reason bucket. Findings are additional, non-exclusive observations.",
    }
    return ReconciliationResult(summary=summary, items=items)


def build_sample_datasets(db: Session, tenant_id: int) -> tuple[list[dict], list[dict]]:
    """Build the synthetic advertiser report + platform export used for demos (deterministic)."""
    repo = TrackingRepository(db, tenant_id)
    rng = random.Random(7781)
    clicks = {c.click_id: c for c in db.scalars(select(Click).where(Click.tenant_id == tenant_id))}
    convs = list(db.scalars(select(Conversion).where(Conversion.tenant_id == tenant_id).order_by(Conversion.id)))
    conv_by_txn = {c.transaction_id: c for c in convs}
    adv: list[dict] = []
    seen = set()
    for p in db.scalars(select(AdvertiserPostback).where(AdvertiserPostback.tenant_id == tenant_id).order_by(AdvertiserPostback.id)):
        if not p.transaction_id or p.transaction_id in seen:
            continue
        seen.add(p.transaction_id)
        raw_click = p.click_id or next((v for k, v in (kv.split("=", 1) for kv in p.raw_query.split("&") if "=" in kv) if v in clicks), None)
        click = clicks.get(raw_click or "")
        conv = conv_by_txn.get(p.transaction_id)
        adv.append({
            "transaction_id": p.transaction_id, "click_id": raw_click or "", "campaign_id": p.campaign_ref or "",
            "publisher_id": repo.pub_ext(click.publisher_id) if click else "",
            "conversion_time": (p.conversion_time or p.received_at).isoformat(), "status": "approved" if p.status_sent != "rejected" else "rejected",
            "revenue": f"{Decimal(p.amount):.2f}" if p.amount is not None else "",
            "payout": f"{Decimal(conv.payout):.2f}" if conv else "", "currency": p.currency,
        })
    # deterministic injected differences
    if not adv or not convs:
        return [], []  # nothing to reconcile for this tenant (e.g. no conversions yet)
    eligible = [r for r in adv if r["payout"] and r["transaction_id"] in conv_by_txn and "9010" not in r["transaction_id"]]
    picks = rng.sample(eligible, min(6, len(eligible)))
    for r in picks[:2]:
        r["revenue"] = f"{Decimal(r['revenue']) + Decimal('5.00'):.2f}"
    for r in picks[2:4]:
        r["payout"] = f"{Decimal(r['payout']) + Decimal('1.50'):.2f}"
    for r in picks[4:6]:
        r["publisher_id"] = "PUB010" if r["publisher_id"] != "PUB010" else "PUB001"
    non_converting = [k for k, c in clicks.items() if k.startswith("CLK1") and len(k) > 6 and k not in {x.click_id for x in convs}]
    for i, cid in enumerate(rng.sample(non_converting, min(4, len(non_converting)))):
        c = clicks[cid]
        adv.append({"transaction_id": f"TXN-ADVONLY-{i + 1:03d}", "click_id": cid, "campaign_id": repo.camp_ext(c.campaign_id),
                    "publisher_id": repo.pub_ext(c.publisher_id), "conversion_time": (c.clicked_at + timedelta(minutes=30)).isoformat(),
                    "status": "approved", "revenue": f"{Decimal(repo.campaigns[c.campaign_id].default_revenue or 10):.2f}", "payout": "", "currency": "USD"})
    for i in range(2):
        adv.append({"transaction_id": f"TXN-ADVONLY-NOCLICK-{i + 1:03d}", "click_id": "", "campaign_id": "CMP009", "publisher_id": "",
                    "conversion_time": datetime(2026, 11, 15 + i, 12, 0).isoformat(), "status": "approved", "revenue": "60.00", "payout": "", "currency": "USD"})
    plat = [{
        "conversion_id": c.conversion_ref, "transaction_id": c.transaction_id or "", "click_id": c.click_id or "",
        "campaign_id": repo.camp_ext(c.campaign_id), "publisher_id": repo.pub_ext(c.publisher_id), "advertiser_id": repo.adv_ext(c.advertiser_id),
        "status": c.status, "revenue": f"{Decimal(c.revenue):.2f}", "payout": f"{Decimal(c.payout):.2f}", "currency": c.currency,
        "conversion_time": c.conversion_time.isoformat(), "recorded_at": c.created_at.isoformat(),
    } for c in convs]
    return adv, plat


def rows_from_dicts(rows: list[dict], kind: str) -> list[dict]:
    """Convert sample dicts into the parsed-row format via the same CSV validator (single code path)."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    return parse_csv(buf.getvalue().encode(), kind, max_rows=1_000_000)
