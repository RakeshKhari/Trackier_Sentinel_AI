#!/usr/bin/env python
"""Local progress dashboard: runs every test layer + the demo readiness check against the RUNNING app, walks the
4-minute demo in a real browser capturing screenshots, and writes a self-contained HTML report.

Usage:  .venv/bin/python scripts/progress_dashboard.py [--open]
Output: automation/artifacts/progress/index.html
Requires ./scripts/start.sh running (backend :8000, frontend :5173). Uses 3 logins (login is limited to 10/min).
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "automation" / "artifacts" / "progress"
PY = str(ROOT / ".venv" / "bin" / "python")
API, WEB = "http://127.0.0.1:8000", "http://127.0.0.1:5173"

DEMO = [  # (time, title, deep link, element that proves the step rendered)
    ("0:00", "Overview & business impact", "/", "business-impact"),
    ("0:35", "AI Command Center: missing conversions for CMP001", "/command-center?q=Why%20are%20conversions%20missing%20for%20campaign%20CMP001%3F", "issue-category"),
    ("1:15", "Attribution Detective: click CLK102", "/attribution?click=CLK102", "break-point"),
    ("1:50", "Postback Validator + ADV001 live diff", "/postbacks?example=mapping&adv=ADV001", "validation-findings"),
    ("2:30", "Campaign Health: CMP004", "/campaigns?c=CMP004", "anomaly-CVR_DECLINE"),
    ("3:00", "Conversion Reconciliation (sample)", "/reconciliation?sample=1", "recon-result"),
    ("3:35", "Traffic Intelligence: CMP008", "/traffic?campaign=CMP008", "traffic-segments"),
]


def run(cmd: list[str], cwd: Path, env: dict | None = None, timeout: int = 900) -> tuple[int, str, float]:
    t = time.monotonic()
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or ""), time.monotonic() - t


def junit_counts(path: Path) -> dict:
    c = {"passed": 0, "failed": 0, "skipped": 0, "tests": []}
    if not path.exists():
        return c
    for tc in ET.parse(path).getroot().iter("testcase"):
        status = "failed" if tc.find("failure") is not None or tc.find("error") is not None else "skipped" if tc.find("skipped") is not None else "passed"
        c[status] += 1
        c["tests"].append((f"{tc.get('classname', '').split('.')[-1]}::{tc.get('name')}", status, float(tc.get("time", 0))))
    return c


def services() -> list[dict]:
    out = []
    try:
        h = httpx.get(f"{API}/api/v1/health", timeout=5).json()
        out.append({"name": "Backend API", "url": f"{API}/docs", "ok": h.get("status") == "ok", "detail": f"db {h.get('database')} · AI mode: {h.get('ai_mode')}"})
    except httpx.HTTPError:
        out.append({"name": "Backend API", "url": API, "ok": False, "detail": "not reachable"})
    try:
        ok = httpx.get(WEB, timeout=5).status_code == 200
        out.append({"name": "Frontend", "url": WEB, "ok": ok, "detail": "Vite dev server"})
    except httpx.HTTPError:
        out.append({"name": "Frontend", "url": WEB, "ok": False, "detail": "not reachable"})
    return out


def capture_demo() -> list[dict]:
    from playwright.sync_api import sync_playwright

    shots = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{WEB}/login")
        pg.get_by_test_id("login-submit").click()
        pg.get_by_test_id("kpi-grid").wait_for(timeout=30000)
        for when, title, link, proof in DEMO:
            start = time.monotonic()
            ok, note = True, ""
            try:
                pg.goto(WEB + link)
                pg.get_by_test_id(proof).first.wait_for(timeout=60000)
                pg.wait_for_timeout(700)
                if link != "/" and not link.startswith("/command-center"):
                    # bring the scenario's result (not the form above it) into the captured viewport
                    pg.evaluate("""(id) => { const el = document.querySelector(`[data-testid="${id}"]`);
                        const box = el.closest('[data-testid="investigation-result"]') || el.closest('section') || el;
                        box.scrollIntoView({block: 'start'}); window.scrollBy(0, -72); }""", proof)
                    pg.wait_for_timeout(300)
            except Exception as exc:  # noqa: BLE001 - record and continue
                ok, note = False, type(exc).__name__
            img = pg.screenshot(type="jpeg", quality=72)
            shots.append({"time": when, "title": title, "link": link, "ok": ok and not errors, "note": note or ("; ".join(errors[:2]) if errors else ""),
                          "seconds": round(time.monotonic() - start, 1), "img": base64.b64encode(img).decode()})
            errors.clear()
        m = b.new_context(viewport={"width": 390, "height": 844}, storage_state=ctx.storage_state()).new_page()
        m.goto(f"{WEB}/")
        m.get_by_test_id("kpi-grid").wait_for(timeout=30000)
        m.wait_for_timeout(800)
        shots.append({"time": "mobile", "title": "Overview at 390px (phone)", "link": "/", "ok": m.evaluate("document.documentElement.scrollWidth") <= 390,
                      "note": "", "seconds": 0, "img": base64.b64encode(m.screenshot(type="jpeg", quality=72)).decode(), "mobile": True})
        b.close()
    return shots


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--open", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc)
    svc = services()
    if not all(s["ok"] for s in svc):
        print("App not running - start it with ./scripts/start.sh")
        return 2

    layers = []
    print("backend tests…", flush=True)
    rc, out, dur = run([PY, "-m", "pytest", "-q", f"--junitxml={OUT / 'backend.xml'}"], ROOT / "backend")
    layers.append({"name": "Backend unit & integration (pytest)", "rc": rc, "dur": dur, **junit_counts(OUT / "backend.xml")})

    print("frontend type-check + unit tests…", flush=True)
    rc_t, out_t, dur_t = run(["npx", "tsc", "-b", "--noEmit"], ROOT / "frontend")
    layers.append({"name": "Frontend type-check (tsc)", "rc": rc_t, "dur": dur_t, "passed": int(rc_t == 0), "failed": int(rc_t != 0), "skipped": 0, "tests": []})
    rc, out, dur = run(["npx", "vitest", "run", "--reporter=json", f"--outputFile={OUT / 'vitest.json'}"], ROOT / "frontend")
    vt = json.loads((OUT / "vitest.json").read_text()) if (OUT / "vitest.json").exists() else {}
    vtests = [(f"{Path(f['name']).name}::{a['title']}", "passed" if a["status"] == "passed" else "failed", (a.get("duration") or 0) / 1000)
              for f in vt.get("testResults", []) for a in f.get("assertionResults", [])]
    layers.append({"name": "Frontend unit (vitest)", "rc": rc, "dur": dur, "passed": vt.get("numPassedTests", 0),
                   "failed": vt.get("numFailedTests", 0), "skipped": vt.get("numPendingTests", 0), "tests": vtests})

    print("API + Playwright E2E…", flush=True)
    env = {**__import__("os").environ, "PYTHONPATH": str(ROOT / "automation"), "QA_ARTIFACTS_DIR": str(OUT / "e2e")}
    rc, out, dur = run([PY, "-m", "pytest", "tests/api", "tests/e2e", "tests/staging", "-q", f"--junitxml={OUT / 'e2e.xml'}"], ROOT / "automation", env=env)
    layers.append({"name": "API workflows + Playwright E2E (incl. demo flow)", "rc": rc, "dur": dur, **junit_counts(OUT / "e2e.xml")})

    print("demo readiness…", flush=True)
    time.sleep(2)
    rc, demo_out, dur = run([PY, "scripts/demo_check.py"], ROOT)
    checks = [(m.group(2).strip(), m.group(1) == "PASS", m.group(3).strip()) for m in re.finditer(r"^(PASS|FAIL)  (.+?)  (.*)$", demo_out, re.M)]
    layers.append({"name": "Demo readiness (scripts/demo_check.py)", "rc": rc, "dur": dur, "passed": sum(c[1] for c in checks),
                   "failed": sum(not c[1] for c in checks), "skipped": 0, "tests": []})

    print("walking the demo in a browser…", flush=True)
    shots = capture_demo()

    page = render(svc, layers, checks, shots, started)
    (OUT / "index.html").write_text(page, encoding="utf-8")
    total_fail = sum(layer["failed"] for layer in layers) + sum(not s["ok"] for s in shots)
    print(f"\nDashboard: {OUT / 'index.html'}  ({'ALL GREEN' if total_fail == 0 else f'{total_fail} problem(s)'})")
    if args.open:
        subprocess.run(["open", str(OUT / "index.html")], check=False)
    return 0 if total_fail == 0 else 1


def render(svc, layers, checks, shots, started) -> str:
    e = html.escape
    total = sum(x["passed"] for x in layers)
    failed = sum(x["failed"] for x in layers)
    skipped = sum(x["skipped"] for x in layers)
    demo_ok = all(s["ok"] for s in shots)
    green = failed == 0 and demo_ok and all(s["ok"] for s in svc)

    def pill(ok, yes="pass", no="fail"):
        return f'<span class="pill {"ok" if ok else "bad"}">{yes if ok else no}</span>'

    svc_html = "".join(f'<div class="card svc"><div><b>{e(s["name"])}</b><div class="muted">{e(s["detail"])}</div>'
                       f'<a href="{e(s["url"])}">{e(s["url"])}</a></div>{pill(s["ok"], "running", "down")}</div>' for s in svc)
    layer_rows = "".join(
        f'<tr><td>{e(x["name"])}</td><td class="num">{x["passed"]}</td><td class="num {"badtxt" if x["failed"] else ""}">{x["failed"]}</td>'
        f'<td class="num">{x["skipped"]}</td><td class="num">{x["dur"]:.1f}s</td><td>{pill(x["failed"] == 0)}</td></tr>' for x in layers)
    bars = "".join(
        f'<div class="bar"><span class="label">{e(x["name"])}</span><span class="track"><span class="fill" style="width:{(x["passed"] / max(1, x["passed"] + x["failed"] + x["skipped"])) * 100:.1f}%"></span>'
        f'<span class="skip" style="width:{(x["skipped"] / max(1, x["passed"] + x["failed"] + x["skipped"])) * 100:.1f}%"></span></span>'
        f'<span class="num">{x["passed"]}/{x["passed"] + x["failed"]}{" +" + str(x["skipped"]) + " skipped" if x["skipped"] else ""}</span></div>' for x in layers)
    check_rows = "".join(f'<tr><td>{pill(ok)}</td><td>{e(n)}</td><td class="muted">{e(d)}</td></tr>' for n, ok, d in checks)
    shot_html = "".join(
        f'<figure class="shot{" mobile" if s.get("mobile") else ""}"><figcaption><span class="time">{e(s["time"])}</span> {e(s["title"])} {pill(s["ok"], "rendered", "problem")}'
        f'<span class="muted"> {e(s["link"])}{" · " + str(s["seconds"]) + "s" if s["seconds"] else ""}{" · " + e(s["note"]) if s["note"] else ""}</span></figcaption>'
        f'<img loading="lazy" alt="{e(s["title"])}" src="data:image/jpeg;base64,{s["img"]}"></figure>' for s in shots)
    details = "".join(
        f'<details><summary>{e(x["name"])} - {len(x["tests"])} tests</summary><table>' +
        "".join(f'<tr><td>{pill(st == "passed", "pass", st)}</td><td class="mono">{e(n)}</td><td class="num">{t:.2f}s</td></tr>' for n, st, t in x["tests"]) +
        "</table></details>" for x in layers if x["tests"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sentinel Progress</title>
<style>
:root{{--bg:#f8fafc;--card:#fff;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--ok:#0a8a3a;--okbg:#dcfce7;--bad:#b42318;--badbg:#fee4e2;--brand:#1f63db;--skip:#cbd5e1}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--bg:#0b1220;--card:#131c31;--ink:#e2e8f0;--muted:#94a3b8;--line:#1e293b;--okbg:#0b3a22;--badbg:#4a1515;--ok:#4ade80;--bad:#fca5a5;--skip:#334155}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Inter,system-ui,sans-serif}}
main{{max-width:1240px;margin:0 auto;padding:24px 16px 64px}}h1{{font-size:24px;margin:0}}h2{{font-size:15px;margin:28px 0 10px}}
.muted{{color:var(--muted);font-size:12px}}.mono{{font-family:ui-monospace,monospace;font-size:12px}}a{{color:var(--brand)}}
.hero{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:16px;align-items:flex-end}}
.status{{font-size:13px;font-weight:600;padding:6px 12px;border-radius:999px}}.status.ok{{background:var(--okbg);color:var(--ok)}}.status.bad{{background:var(--badbg);color:var(--bad)}}
.grid{{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}}.kpi b{{display:block;font-size:26px;font-variant-numeric:tabular-nums}}
.svc{{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}}
table{{width:100%;border-collapse:collapse;background:var(--card)}}td,th{{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}th{{font-size:11px;text-transform:uppercase;color:var(--muted)}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}.badtxt{{color:var(--bad);font-weight:600}}
.pill{{display:inline-block;font-size:11px;font-weight:600;padding:1px 8px;border-radius:6px}}.pill.ok{{background:var(--okbg);color:var(--ok)}}.pill.bad{{background:var(--badbg);color:var(--bad)}}
.bar{{display:grid;grid-template-columns:minmax(0,320px) 1fr 130px;gap:10px;align-items:center;margin:6px 0}}.bar .label{{font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.track{{display:flex;height:10px;background:var(--line);border-radius:5px;overflow:hidden}}.fill{{background:var(--ok)}}.skip{{background:var(--skip)}}
.shots{{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,560px),1fr))}}
.shot{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}}.shot img{{display:block;width:100%;height:auto;border-top:1px solid var(--line)}}
.shot figcaption{{padding:10px 12px;font-weight:600}}.shot.mobile img{{max-width:320px;margin:0 auto}}.time{{font-family:ui-monospace,monospace;color:var(--brand);margin-right:4px}}
details{{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:8px 0;padding:6px 10px}}summary{{cursor:pointer;font-weight:600}}
.note{{border-left:3px solid #c98a00;padding:8px 12px;background:var(--card);border-radius:6px;margin-top:12px;font-size:13px}}
@media (max-width:640px){{.bar{{grid-template-columns:1fr 60px}}.bar .track{{grid-column:1/-1;order:3}}}}
</style></head><body><main>
<div class="hero"><div><h1>Trackier Sentinel AI: local progress</h1>
<div class="muted">Generated {started:%Y-%m-%d %H:%M UTC} by scripts/progress_dashboard.py · all results from this machine's run · synthetic demo data</div></div>
<span class="status {"ok" if green else "bad"}">{"All green - ready to present" if green else "Attention needed"}</span></div>
<h2>Running services</h2><div class="grid">{svc_html}</div>
<h2>Summary</h2><div class="grid">
<div class="card kpi"><span class="muted">Checks passed</span><b>{total}</b></div>
<div class="card kpi"><span class="muted">Failed</span><b class="{"badtxt" if failed else ""}">{failed}</b></div>
<div class="card kpi"><span class="muted">Skipped (staging, by design)</span><b>{skipped}</b></div>
<div class="card kpi"><span class="muted">Demo steps rendered</span><b>{sum(s["ok"] for s in shots)}/{len(shots)}</b></div></div>
<h2>Test layers</h2><div class="card">{bars}</div>
<table><tr><th>Layer</th><th class="num">Passed</th><th class="num">Failed</th><th class="num">Skipped</th><th class="num">Duration</th><th></th></tr>{layer_rows}</table>
<h2>Demo readiness: every quoted figure and scenario</h2><table>{check_rows}</table>
<h2>The 4-minute demo, captured from the running app</h2><div class="shots">{shot_html}</div>
<div class="note">The app ran in the AI mode shown under "Running services". In demo mode, explanations come from deterministic evidence rules, not an LLM.
No integration with a live Trackier environment is used; all data is synthetic.</div>
<h2>Individual tests</h2>{details}
</main></body></html>"""


if __name__ == "__main__":
    sys.exit(main())
