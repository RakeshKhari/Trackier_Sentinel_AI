#!/usr/bin/env python
"""Capture every screen of the running app into a local gallery: automation/artifacts/ui-tour/index.html
Usage: .venv/bin/python scripts/ui_tour.py [--open]   (requires ./scripts/start.sh running; 1 login)"""
from __future__ import annotations

import argparse
import base64
import html
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "automation" / "artifacts" / "ui-tour"
WEB = "http://127.0.0.1:5173"

# (file, title, path, element proving it rendered, scroll target or None, full page?)
SCREENS = [
    ("01_overview", "Overview: KPIs, business impact, charts, alerts", "/", "business-impact", None, True),
    ("02_command_center", "AI Command Center: question routed and investigated", "/command-center?q=Why%20are%20conversions%20missing%20for%20campaign%20CMP001%3F", "issue-category", None, True),
    ("03_attribution", "Attribution Detective: CLK102 lifecycle, break point, hypotheses, correlations", "/attribution?click=CLK102", "break-point", "investigation-result", True),
    ("04_postbacks", "Postback Validator: mapping errors + diff against ADV001 live postbacks", "/postbacks?example=mapping&adv=ADV001", "validation-findings", None, True),
    ("05_campaign_health", "Campaign Health: CMP004 conversion-rate decline", "/campaigns?c=CMP004", "anomaly-CVR_DECLINE", None, True),
    ("06_traffic", "Traffic Intelligence: PUB007 high-risk pattern", "/traffic?campaign=CMP008", "traffic-segments", None, True),
    ("07_reconciliation", "Conversion Reconciliation: sample datasets", "/reconciliation?sample=1", "recon-result", None, True),
    ("08_qa", "QA Release Guardian: suites, runs, triaged failures", "/qa", "qa-suites", None, True),
    ("09_history", "Investigation History", "/history", "history-table", None, True),
    ("10_settings", "Settings: AI runtime, security, Trackier integration, thresholds, audit", "/settings", "trackier-integration", None, True),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--open", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    shots, problems = [], []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: problems.append(f"page error: {e}"))
        pg.goto(f"{WEB}/login")
        pg.screenshot(path=str(OUT / "00_login.png"))
        shots.append(("00_login", "Sign in (local demo accounts)"))
        pg.get_by_test_id("login-email").fill("admin@demo.sentinel")
        pg.get_by_test_id("login-password").fill("Admin@123")
        pg.get_by_test_id("login-submit").click()
        pg.get_by_test_id("kpi-grid").wait_for(timeout=30000)
        for name, title, path, proof, scroll, full in SCREENS:
            pg.goto(WEB + path)
            try:
                pg.get_by_test_id(proof).first.wait_for(timeout=60000)
            except Exception:  # noqa: BLE001
                problems.append(f"{name}: '{proof}' did not render")
            pg.wait_for_timeout(1200)
            pg.screenshot(path=str(OUT / f"{name}.png"), full_page=full)
            shots.append((name, title))
        pg.goto(f"{WEB}/")
        pg.get_by_test_id("open-demo-guide").click()
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(OUT / "11_demo_guide.png"))
        shots.append(("11_demo_guide", "Demo guide: 4-minute script with one-click steps"))
        m = b.new_context(viewport={"width": 390, "height": 844}, storage_state=ctx.storage_state()).new_page()
        for name, path, title in (("12_mobile_overview", "/", "Phone (390px): Overview"), ("13_mobile_attribution", "/attribution?click=CLK105", "Phone (390px): Attribution result")):
            m.goto(WEB + path)
            m.wait_for_timeout(2500)
            m.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
            shots.append((name, title))
        b.close()
    cards = "".join(
        f'<section id="{n}"><h2>{html.escape(t)}</h2><a href="{n}.png" target="_blank"><img loading="lazy" alt="{html.escape(t)}" '
        f'src="data:image/png;base64,{base64.b64encode((OUT / f"{n}.png").read_bytes()).decode()}"></a></section>' for n, t in shots)
    toc = "".join(f'<li><a href="#{n}">{html.escape(t)}</a></li>' for n, t in shots)
    (OUT / "index.html").write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sentinel UI Tour</title><style>
:root{{--bg:#f1f5f9;--card:#fff;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--brand:#1f63db}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--bg:#0b1220;--card:#131c31;--ink:#e2e8f0;--muted:#94a3b8;--line:#1e293b}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Inter,system-ui,sans-serif}}main{{max-width:1500px;margin:0 auto;padding:24px 16px 64px}}
h1{{margin:0;font-size:24px}}h2{{font-size:15px;margin:0 0 10px}}.muted{{color:var(--muted)}}a{{color:var(--brand)}}
ol{{columns:2;font-size:13px}}@media (max-width:700px){{ol{{columns:1}}}}
section{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin:18px 0}}
img{{display:block;max-width:100%;height:auto;border:1px solid var(--line);border-radius:8px;margin:0 auto}}
</style></head><body><main><h1>Trackier Sentinel AI: UI tour</h1>
<p class="muted">Captured live from http://127.0.0.1:5173 as admin@demo.sentinel. Synthetic demo tenant; AI mode as shown in each header badge. Click any screenshot to open it full size.</p>
{('<p style="color:#b42318">' + html.escape('; '.join(problems)) + '</p>') if problems else ''}
<ol>{toc}</ol>{cards}</main></body></html>""", encoding="utf-8")
    print(f"UI tour: {OUT / 'index.html'} ({len(shots)} screens, {len(problems)} problem(s))")
    if args.open:
        subprocess.run(["open", str(OUT / "index.html")], check=False)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
