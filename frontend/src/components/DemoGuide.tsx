import { PlayCircle, X } from "lucide-react";
import { Link } from "react-router-dom";

/** Four-minute demo script. Every step is a deep link that opens the screen and runs the scenario on synthetic data. */
export const DEMO_STEPS = [
  { time: "0:00", title: "Overview: what is broken and what it costs", link: "/",
    say: "Every number here is computed from tracking records - synthetic in this demo. The impact panel turns open findings into unattributed conversions, uncredited payouts and duplicate exposure; the shortfall is explicitly an estimate." },
  { time: "0:35", title: "Ask in plain language", link: "/command-center?q=" + encodeURIComponent("Why are conversions missing for campaign CMP001?"),
    say: "The question is routed to a deterministic workflow. Python finds 18 rejected postbacks and the change point on 2026-11-25; the explanation separates confirmed facts from ranked hypotheses." },
  { time: "1:15", title: "Trace one click end to end (CLK102)", link: "/attribution?click=CLK102",
    say: "The lifecycle shows exactly where it broke: step 5, the postback carried the click ID in 'p1'. Competing hypotheses are weighed with evidence for and against, and confidence is capped by evidence strength." },
  { time: "1:50", title: "Prove the integration changed", link: "/postbacks?example=mapping&adv=ADV001",
    say: "Static validation flags the {p1} mapping and missing token, and the diff against ADV001's real postbacks shows CMP001 stopped sending click_id and started sending p1 - no request is sent anywhere." },
  { time: "2:30", title: "Tracking fault vs funnel problem (CMP004)", link: "/campaigns?c=CMP004",
    say: "CVR fell 62% with stable clicks, zero rejected postbacks and the drop spread across all publishers - so it points to the advertiser side, held at medium confidence because platform data cannot see the funnel." },
  { time: "3:00", title: "Reconcile with the advertiser", link: "/reconciliation?sample=1",
    say: "Every unmatched advertiser conversion gets exactly one reason - missing click ID, rejected, pending - and the buckets sum to the gap. Duplicates and revenue mismatches are listed separately; download the CSV for finance." },
  { time: "3:35", title: "Traffic quality without false accusations", link: "/traffic?campaign=CMP008",
    say: "PUB007 has four independent signals, so it is a high-risk pattern; a publisher with one signal is only 'unusual'. Nothing is labelled fraud." },
  { time: "3:50", title: "Close", link: "/",
    say: "Deterministic facts, evidence-weighted explanations, honest confidence. Claude is the only LLM; this run is in the mode shown in the header badge." },
];

export function DemoGuide({ open, onClose }: { open: boolean; onClose: () => void }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50" data-testid="demo-guide">
      <div className="absolute inset-0 bg-black/30" onClick={onClose} />
      <aside className="absolute inset-y-0 right-0 flex w-full max-w-md flex-col bg-white shadow-xl">
        <header className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <p className="text-sm font-semibold text-slate-900">4-minute demo guide</p>
            <p className="text-xs text-slate-500">Synthetic tracking data · no live integrations</p>
          </div>
          <button onClick={onClose} aria-label="Close demo guide" className="rounded p-1 text-slate-500 hover:bg-slate-100"><X className="h-5 w-5" /></button>
        </header>
        <ol className="flex-1 space-y-3 overflow-y-auto p-5">
          {DEMO_STEPS.map((s, i) => (
            <li key={i} className="rounded-lg border border-slate-200 p-3" data-testid="demo-step">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="font-mono text-[11px] text-brand-700">{s.time}</p>
                  <p className="text-sm font-semibold text-slate-800">{s.title}</p>
                </div>
                <Link to={s.link} onClick={onClose} data-testid={`demo-go-${i}`}
                  className="inline-flex flex-none items-center gap-1 rounded-md bg-brand-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-brand-700">
                  <PlayCircle className="h-3.5 w-3.5" />Open
                </Link>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{s.say}</p>
            </li>
          ))}
        </ol>
        <footer className="border-t border-slate-200 px-5 py-3 text-[11px] text-slate-500">
          Before presenting: run <code className="font-mono">.venv/bin/python scripts/demo_check.py</code> to verify every scenario.
        </footer>
      </aside>
    </div>
  );
}
