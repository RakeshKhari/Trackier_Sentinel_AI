"""Postback Configuration Validator - deterministic rule engine driven by configurable integration profiles.

Never sends any request to the validated URL. Secret values are masked in every output.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta
from typing import Literal
from urllib.parse import parse_qsl, quote, urlsplit

from pydantic import BaseModel, Field

from app.core.masking import is_secret_param, looks_like_macro, mask_secret, mask_url, safe_netloc
from app.models.entities import PostbackProfile

Level = Literal["error", "warning", "info"]

CLICK_ID_ALIASES = {"click_id", "clickid", "clid", "cid", "aff_click_id", "transaction_click_id", "clk", "click"}
AMOUNT_ALIASES = {"amount", "sale_amount", "revenue", "sum", "value", "payout"}
TXN_ALIASES = {"txn_id", "transaction_id", "order_id", "orderid", "tid", "conv_id", "conversion_id"}
PLACEHOLDER_SECRET_RE = re.compile(r"^(x+|0+|1234\d*|your[_\- ]?.*|<.*>|changeme|change_me|token|secret|test|demo|placeholder|null|none|undefined)$", re.I)
PRIVATE_HOST_RE = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|0\.0\.0\.0|.*\.local|.*\.internal|\[?::1\]?)$", re.I)


class ValidationFinding(BaseModel):
    level: Level
    code: str
    field: str | None = None
    parameter: str | None = None
    message: str
    suggestion: str | None = None


class ExtractedParam(BaseModel):
    name: str
    value_masked: str
    is_macro: bool
    macro_name: str | None = None
    is_secret: bool
    mapped_field: str | None = None


class PostbackValidationResult(BaseModel):
    valid: bool
    score: int = Field(ge=0, le=100)
    url_masked: str
    scheme: str | None
    host: str | None
    path: str | None
    profile_id: int | None
    profile_name: str | None
    parameters: list[ExtractedParam]
    findings: list[ValidationFinding]
    missing_required: list[str]
    suggested_url: str | None
    summary: str
    observed: dict | None = None  # comparison with postbacks actually received from the advertiser
    note: str = "Static analysis only - no request was sent to the endpoint."


def _macro_name(value: str, open_: str, close: str) -> str | None:
    if value.startswith(open_) and value.endswith(close) and len(value) > len(open_) + len(close):
        return value[len(open_):-len(close)]
    return None


def validate_postback(url: str, profile: PostbackProfile | None) -> PostbackValidationResult:
    findings: list[ValidationFinding] = []
    raw = (url or "").strip()

    def add(level: Level, code: str, message: str, **kw) -> None:
        findings.append(ValidationFinding(level=level, code=code, message=message, **kw))

    if not raw:
        add("error", "EMPTY_URL", "Postback URL is empty.")
        return _result(raw, None, profile, [], findings, [])
    if len(raw) > 4096:
        add("error", "URL_TOO_LONG", "URL exceeds 4096 characters.")
    if re.search(r"\s", raw):
        add("error", "WHITESPACE", "URL contains whitespace characters; they must be percent-encoded.", suggestion="Encode spaces as %20.")
    if "%" in raw and not (profile and profile.macro_open == "%") and not _all_pct_valid(raw):
        add("error", "BAD_PERCENT_ENCODING", "URL contains malformed percent-encoding (a '%' not followed by two hex digits).")
    try:
        parts = urlsplit(raw)
    except ValueError:
        add("error", "UNPARSEABLE", "URL could not be parsed.")
        return _result(raw, None, profile, [], findings, [])

    if parts.scheme not in ("http", "https"):
        add("error", "BAD_SCHEME", f"Unsupported or missing scheme '{parts.scheme or '-'}'. Expected http(s).", suggestion="Prefix the URL with https://")
    elif parts.scheme == "http" and (profile is None or profile.require_https):
        add("warning", "INSECURE_SCHEME", "Postback uses plain HTTP; tokens and conversion data travel unencrypted.", suggestion="Use https://")
    if not parts.netloc:
        add("error", "MISSING_HOST", "URL has no host.")
    else:
        if "@" in parts.netloc:
            add("warning", "CREDENTIALS_IN_URL", "URL embeds credentials in the authority section (removed from all output).")
        if parts.hostname and PRIVATE_HOST_RE.match(parts.hostname):
            add("warning", "PRIVATE_HOST", f"Host '{parts.hostname}' is a local/private address that an external advertiser or publisher server cannot reach.")
    if re.search(r"%(7B|7D|5B|5D|24%7B)", parts.query, re.I):
        add("warning", "ENCODED_MACRO", "Macro delimiters are percent-encoded (e.g. %7B...%7D); most tracking systems only substitute literal macros, so the placeholder would be sent verbatim.",
            suggestion="Use literal macro delimiters in the template.")
    if parts.fragment:
        add("warning", "FRAGMENT", "URL contains a #fragment, which is never sent to the server.")

    # Bracket balance across the query for the profile's macro syntax
    open_, close = (profile.macro_open, profile.macro_close) if profile else ("{", "}")
    if raw.count(open_) != raw.count(close) and open_ != close:
        add("error", "UNBALANCED_MACRO", f"Unbalanced macro delimiters: {raw.count(open_)} '{open_}' vs {raw.count(close)} '{close}'.")

    pairs = parse_qsl(parts.query, keep_blank_values=True)
    if not pairs:
        add("error", "NO_PARAMETERS", "URL has no query parameters; conversion data cannot be transmitted.")
    dup = [k for k, n in Counter(k for k, _ in pairs).items() if n > 1]
    for k in dup:
        add("warning", "DUPLICATE_PARAMETER", f"Parameter '{k}' appears more than once; receivers may read only the first or last value.", parameter=k)

    fields = (profile.fields if profile else {}) or {}
    param_to_field = {spec["param"]: f for f, spec in fields.items()}
    params: list[ExtractedParam] = []
    secret_params = {spec["param"] for spec in fields.values() if spec.get("kind") == "secret"}
    known_macros = {spec.get("macro") for spec in fields.values() if spec.get("macro")}
    macro_field = {spec.get("macro"): f for f, spec in fields.items() if spec.get("macro")}
    for name, value in pairs:
        macro = _macro_name(value, open_, close)
        secret = is_secret_param(name) or name in secret_params
        shown = mask_secret(value) if secret else value  # secrets are masked in EVERY message, even macro-shaped ones
        params.append(ExtractedParam(name=name, value_masked=shown, is_macro=macro is not None or looks_like_macro(value),
                                     macro_name=None if secret else macro, is_secret=secret, mapped_field=param_to_field.get(name)))
        if not value:
            add("warning", "EMPTY_VALUE", f"Parameter '{name}' has an empty value.", parameter=name)
        if looks_like_macro(value) and macro is None:
            add("warning", "FOREIGN_MACRO_SYNTAX", f"Parameter '{name}' uses macro syntax '{shown}' that does not match this profile's {open_}…{close} syntax.",
                parameter=name, suggestion=f"Use {open_}macro{close} syntax for this integration.")
        if macro is not None and profile and macro not in known_macros and not secret:
            ci = next((m for m in known_macros if m.lower() == macro.lower()), None)
            if ci:
                add("error" if fields[macro_field[ci]].get("required") else "warning", "MACRO_CASE_MISMATCH",
                    f"Macro {open_}{macro}{close} in '{name}' differs only by letter case from the registered {open_}{ci}{close}; macro substitution is usually case-sensitive.",
                    parameter=name, field=macro_field[ci], suggestion=f"Use {open_}{ci}{close}")
            else:
                add("warning", "UNKNOWN_MACRO", f"Macro {open_}{macro}{close} in '{name}' is not registered in the profile's macro registry.",
                    parameter=name, suggestion="Register the macro or replace it with a supported one.")
        if secret and value and macro is None and not looks_like_macro(value):
            if PLACEHOLDER_SECRET_RE.match(value):
                add("error", "PLACEHOLDER_SECRET", f"Security parameter '{name}' contains a placeholder value ({shown}), not a real token; every postback would be rejected.",
                    parameter=name, suggestion="Replace it with the advertiser's real token, shared via a secure channel.")
            else:
                add("info", "SECRET_PRESENT", f"Security parameter '{name}' carries a literal value (masked as {shown}).", parameter=name)
        if name.lower() in AMOUNT_ALIASES and value and macro is None and re.fullmatch(r"-?\d+(\.\d+)?", value):
            add("warning", "HARDCODED_AMOUNT", f"'{name}' is hard-coded to {value}; every conversion will report the same value.", parameter=name,
                suggestion="Use the integration's amount macro.")

    missing_required: list[str] = []
    by_name = {k: v for k, v in pairs}
    for field, spec in fields.items():
        pname, expected_macro, kind = spec["param"], spec.get("macro") or "", spec.get("kind", "macro")
        expected_value = f"{open_}{expected_macro}{close}" if expected_macro else None
        if pname in by_name:
            value = by_name[pname]
            if kind == "secret":
                if not value:
                    add("error", "EMPTY_SECRET", f"Security parameter '{pname}' is empty.", field=field, parameter=pname)
                elif looks_like_macro(value):
                    add("warning", "SECRET_AS_MACRO", f"Security parameter '{pname}' contains a macro placeholder; the receiving platform expects the actual token value.", field=field, parameter=pname)
                continue
            if kind == "literal":
                continue
            if expected_value and value != expected_value:
                level: Level = "error" if spec.get("required") else "warning"
                shown = mask_secret(value) if is_secret_param(pname) else value
                other = macro_field.get(_macro_name(value, open_, close) or "")
                if other and other != field and _macro_name(value, open_, close) is not None:
                    add(level, "SWAPPED_MACROS",
                        f"'{pname}' ({field}) carries {shown}, which is the macro for '{other}'. The two fields look swapped or mis-mapped, "
                        f"so {field} values would be recorded as {other}.", field=field, parameter=pname, suggestion=f"Set {pname}={expected_value}")
                elif (_macro_name(value, open_, close) or "").lower() == expected_macro.lower():
                    pass  # reported as MACRO_CASE_MISMATCH above
                else:
                    add(level, "SUSPICIOUS_MAPPING",
                        f"'{pname}' ({field}) is mapped to '{shown}' but the profile expects {expected_value}.",
                        field=field, parameter=pname, suggestion=f"Set {pname}={expected_value}")
            continue
        # not found by exact name: look for the macro under a different parameter name
        alt = next((k for k, v in pairs if expected_value and v == expected_value), None)
        if alt:
            add("error" if spec.get("required") else "warning", "WRONG_PARAMETER_NAME",
                f"{field} macro {expected_value} is sent as '{alt}' but the profile expects parameter '{pname}'.",
                field=field, parameter=alt, suggestion=f"Rename '{alt}' to '{pname}'.")
            if spec.get("required"):
                missing_required.append(field)
            continue
        if spec.get("required"):
            missing_required.append(field)
            add("error", "MISSING_REQUIRED", f"Required {field} parameter '{pname}' is missing.", field=field, parameter=pname,
                suggestion=f"Add {pname}={expected_value or '<secure token>'}")
        else:
            add("info", "MISSING_OPTIONAL", f"Optional {field} parameter '{pname}' is not present.", field=field, parameter=pname)

    # click-id propagation sanity when no profile is selected
    if not profile:
        if not any(k.lower() in CLICK_ID_ALIASES for k, _ in pairs):
            add("error", "NO_CLICK_ID", "No recognizable click ID parameter found; conversions cannot be attributed.")
        if not any(k.lower() in TXN_ALIASES for k, _ in pairs):
            add("warning", "NO_TRANSACTION_ID", "No transaction ID parameter found; duplicate detection will be impossible.")
        if not any(is_secret_param(k) for k, _ in pairs):
            add("warning", "NO_SECURITY_TOKEN", "No security token parameter found; endpoint may accept spoofed postbacks.")
    profile_click_macro = (fields.get("click_id") or {}).get("macro")
    for k, v in pairs:
        m = _macro_name(v, open_, close) if v else None
        if k.lower() in CLICK_ID_ALIASES and profile and m and m != profile_click_macro and m not in {"click_id", "CLICK_ID", "sub1", "cid", "clickid"}:
            if not any(f.parameter == k and f.code in ("SUSPICIOUS_MAPPING", "SWAPPED_MACROS", "MACRO_CASE_MISMATCH") for f in findings):
                add("warning", "SUSPICIOUS_CLICK_MACRO", f"Click ID parameter '{k}' carries macro '{v}', which does not look like a click ID macro.", parameter=k)

    suggested = _suggest(parts, pairs, profile) if profile and parts.netloc else None
    return _result(raw, parts, profile, params, findings, missing_required, suggested)


def _all_pct_valid(raw: str) -> bool:
    return all(re.fullmatch(r"[0-9A-Fa-f]{2}", raw[i + 1:i + 3] or "") for i, ch in enumerate(raw) if ch == "%")


def _suggest(parts, pairs, profile: PostbackProfile) -> str:
    open_, close = profile.macro_open, profile.macro_close
    out: list[tuple[str, str]] = []
    used = set()
    current = dict(pairs)
    for field, spec in profile.fields.items():
        pname = spec["param"]
        if spec.get("kind") == "secret":
            out.append((pname, "<SECURE_TOKEN>"))
        elif spec.get("kind") == "literal" or not spec.get("macro"):
            out.append((pname, current.get(pname) or "<VALUE>"))  # keep the user's literal value
        else:
            out.append((pname, f"{open_}{spec['macro']}{close}"))
        used.add(pname)
    expected_values = {f"{open_}{s['macro']}{close}" for s in profile.fields.values() if s.get("macro")}
    for k, v in pairs:
        if k not in used and v not in expected_values and not is_secret_param(k):
            out.append((k, v))
    scheme = "https" if profile.require_https else (parts.scheme or "https")
    query = "&".join(f"{k}={quote(v, safe='{}[]$<>_')}" for k, v in out)  # '#' and '%' are encoded so nothing is truncated
    return f"{scheme}://{safe_netloc(parts)}{parts.path}?{query}"


def compare_with_observed(result: PostbackValidationResult, profile: PostbackProfile | None, postbacks: list, advertiser_ext: str,
                          recent_days: int = 7) -> PostbackValidationResult:
    """Diff the template against parameters the advertiser ACTUALLY sent (deterministic evidence, no network calls)."""
    if not postbacks:
        result.observed = {"advertiser_id": advertiser_ext, "postbacks_analyzed": 0, "params": [],
                           "note": "No postbacks received from this advertiser yet."}
        return result
    end = max(p.received_at for p in postbacks)
    cut = end - timedelta(days=recent_days)
    recent = [p for p in postbacks if p.received_at >= cut]
    older = [p for p in postbacks if p.received_at < cut]
    def share(rows, k):
        return round(sum(1 for p in rows if k in dict(parse_qsl(p.raw_query, keep_blank_values=True))) / len(rows) * 100, 1) if rows else None
    template_params = [k for k, _ in parse_qsl(urlsplit(result.url_masked).query, keep_blank_values=True)] if result.url_masked else []
    seen = Counter(k for p in recent for k in dict(parse_qsl(p.raw_query, keep_blank_values=True)))
    names = list(dict.fromkeys(template_params + [k for k, _ in seen.most_common()]))
    rows = [{"param": k, "in_template": k in template_params, "recent_share_pct": share(recent, k), "earlier_share_pct": share(older, k)} for k in names]
    # Integrations are often configured per offer, so compare per campaign as well as advertiser-wide.
    groups: dict[str, list] = {"all campaigns": postbacks}
    for ref in sorted({p.campaign_ref for p in postbacks if p.campaign_ref}):
        groups[ref] = [p for p in postbacks if p.campaign_ref == ref]
    for label, rows_g in groups.items():
        g_recent = [p for p in rows_g if p.received_at >= cut]
        g_older = [p for p in rows_g if p.received_at < cut]
        if len(g_recent) < 2 or len(g_older) < 2:
            continue
        g_names = set(template_params) | {k for p in g_recent for k in dict(parse_qsl(p.raw_query, keep_blank_values=True))}
        for k in sorted(g_names):
            rs, os_ = share(g_recent, k), share(g_older, k)
            scope = f"{advertiser_ext}/{label}"
            if k in template_params and (os_ or 0) > 50 and (rs or 0) <= 25 and (os_ or 0) - (rs or 0) >= 50:
                result.findings.append(ValidationFinding(level="error", code="OBSERVED_PARAM_DROPPED", parameter=k,
                    message=f"[{scope}] '{k}' was present in {os_}% of earlier postbacks but only {rs}% of the last {len(g_recent)}: the live integration stopped sending it.",
                    suggestion=f"Ask {advertiser_ext} to restore '{k}' in the live postback for {label}."))
            elif k not in template_params and (rs or 0) >= 50 and (os_ or 0) < 10 and not is_secret_param(k):
                result.findings.append(ValidationFinding(level="warning", code="OBSERVED_NEW_PARAM", parameter=k,
                    message=f"[{scope}] '{k}' appeared in {rs}% of recent postbacks (was {os_}% earlier) and is not in this template - it may be carrying a value the template expects elsewhere."))
    result.observed = {"advertiser_id": advertiser_ext, "postbacks_analyzed": len(postbacks), "recent_postbacks": len(recent),
                       "window_start": cut.isoformat(), "params": rows}
    return _rescore(result)


def _rescore(r: PostbackValidationResult) -> PostbackValidationResult:
    errors = sum(1 for f in r.findings if f.level == "error")
    warnings = sum(1 for f in r.findings if f.level == "warning")
    r.valid = errors == 0
    r.score = max(0, 100 - errors * 25 - warnings * 8)
    if errors:
        r.summary = f"Invalid: {errors} error(s) and {warnings} warning(s). " + "; ".join(f.message for f in r.findings if f.level == "error")[:700]
    elif warnings:
        r.summary = f"Valid with {warnings} warning(s). " + "; ".join(f.message for f in r.findings if f.level == "warning")[:700]
    return r


def _result(raw, parts, profile, params, findings, missing_required, suggested=None) -> PostbackValidationResult:
    errors = sum(1 for f in findings if f.level == "error")
    warnings = sum(1 for f in findings if f.level == "warning")
    score = max(0, 100 - errors * 25 - warnings * 8)
    if errors:
        summary = f"Invalid: {errors} error(s) and {warnings} warning(s). " + "; ".join(f.message for f in findings if f.level == "error")[:600]
    elif warnings:
        summary = f"Valid with {warnings} warning(s). " + "; ".join(f.message for f in findings if f.level == "warning")[:600]
    else:
        summary = "Valid: all required parameters are present and correctly mapped."
    return PostbackValidationResult(
        valid=errors == 0, score=score, url_masked=mask_url(raw) if raw else "",
        scheme=parts.scheme if parts else None, host=parts.hostname if parts else None, path=parts.path if parts else None,
        profile_id=profile.id if profile else None, profile_name=profile.name if profile else None,
        parameters=params, findings=findings, missing_required=missing_required,
        suggested_url=suggested, summary=summary,
    )
