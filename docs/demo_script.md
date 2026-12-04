# Trackier Sentinel AI: 4-minute demo script

**Data:** synthetic tracking data (seed 2, window 2026-11-01 → 2026-11-30 UTC). No live Trackier integration; nothing is
sent to any external endpoint. Say this once at the start, and point at the **Synthetic demo data** badge.

**AI mode:** the header badge shows **Demo mode (no LLM)** or **Claude mode · <model>**. In demo mode, explanations
come from deterministic evidence rules. Never describe a demo-mode explanation as Claude-generated.

## Before you present (5 minutes)

```bash
./scripts/start.sh                        # backend :8000, frontend :5173
.venv/bin/python scripts/seed.py          # optional: clean history (stop the backend first, then start it again)
.venv/bin/python scripts/demo_check.py    # must end with "READY TO PRESENT" (31 checks)
```

Open http://127.0.0.1:5173 and sign in as **analyst@demo.sentinel / Analyst@123**. Use a 1440×900 or larger window.
Every step below is also a one-click **Open** button in the in-app **Demo guide** (header, top right). Each link opens
the screen and runs the scenario, so you don't have to type during the demo.

## Script

| Time | Screen (Demo guide step) | Do | Say (every figure is verified by `demo_check.py`) |
|---|---|---|---|
| 0:00 | **Overview** (1) | Point at the impact panel, then the alerts. | "This is tracking health computed live from tracking records, synthetic in this demo. The impact panel turns findings into business terms: 20 advertiser-reported conversions are unattributed, publisher payout for 19 traceable conversions was never credited, 13 publisher notifications failed. The shortfall tile is explicitly an estimate." |
| 0:35 | **AI Command Center** (2) | The question runs automatically. Point at "Routed to…", then the facts and hypotheses. | "I ask in plain English. The question is routed to a deterministic workflow, not to an LLM that writes SQL. Python found 18 rejected postbacks for CMP001 and an integration change point on 25 November. The explanation separates confirmed facts from ranked hypotheses." |
| 1:15 | **Attribution Detective, CLK102** (3) | Point at the red break-point banner, then H1 vs H2 and the correlations card. | "One click, end to end. It broke at step 5: the advertiser sent the click ID in `p1`. Two hypotheses compete. The macro-mapping one wins because the new parameter carries real click IDs, which also contradicts 'the click ID was lost'. Confidence is capped by a deterministic evidence-strength score." |
| 1:50 | **Postback Validator** (4) | Findings appear automatically. Scroll to "Observed live postbacks". | "Static validation flags the `{p1}` mapping and the missing transaction ID and token, with a corrected URL. Then we diff the template against what ADV001 actually sent: CMP001 stopped sending `click_id` and started sending `p1`. No request is sent anywhere." |
| 2:30 | **Campaign Health, CMP004** (5) | Point at the CVR anomaly, then click **Investigate with AI**. | "A different failure: CVR down 62% with stable clicks. The platform rejected nothing, and the drop is spread across every publisher, so it points to the advertiser side, at medium confidence, because platform data can't see the advertiser's funnel. We don't overclaim." |
| 3:00 | **Conversion Reconciliation** (6) | The sample runs automatically. Point at the breakdown, then the findings, then **CSV report**. | "Against the advertiser's report, every unmatched conversion gets exactly one reason, and the bars sum to the gap. Duplicates and revenue mismatches are listed separately. Finance gets the CSV." |
| 3:35 | **Traffic Intelligence, CMP008** (7) | Point at PUB007's four signals. | "PUB007 has four independent signals: a spike, one subnet, an unusual geo, a headless browser. So it's a high-risk pattern. A publisher with one signal is only 'unusual'. We never label fraud." |
| 3:50 | **Overview** (8) | Close. | "Deterministic facts, evidence-weighted explanations, honest confidence. Claude is the only LLM; today it ran in the mode shown in the badge." |

## Things not to say
- No ROI, time-saved or accuracy percentages. None were measured.
- Don't say "live", "connected to Trackier" or "production data". The integration layer is designed to be replaceable, but it isn't connected.
- In demo mode, don't say "Claude found…". Say "the engine found…".

## If something goes wrong
| Symptom | Recovery |
|---|---|
| Red "Cannot reach the Sentinel API" | The backend is down: run `./scripts/start.sh`, then refresh. |
| 429 "Rate limit exceeded" | Wait 60 seconds (30 AI requests/min per user), or switch to a pre-opened tab. |
| A scenario looks different | Stop the backend, run `scripts/seed.py`, start it again, then rerun `demo_check.py`. |
| Claude mode error | The result falls back to the deterministic explanation with an amber "Claude unavailable" badge; say so and continue. |

## Automated rehearsal
`automation/tests/e2e/test_demo_flow.py` clicks through the Demo guide steps exactly as above in a real browser.
It runs as part of `./scripts/run_tests.sh`.
