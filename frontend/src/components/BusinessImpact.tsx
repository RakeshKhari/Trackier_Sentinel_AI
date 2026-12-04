import { ArrowRight, Info } from "lucide-react";
import { Link } from "react-router-dom";

export interface ImpactItem {
  key: string;
  label: string;
  kind: "measured" | "estimate";
  value: number;
  unit: string;
  money: string | null;
  money_label: string | null;
  detail: string;
  link: string;
}

const money = (v: string) => "$" + Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Business impact of tracking issues. Every number is computed server-side from stored records; estimates are labelled. */
export function BusinessImpact({ impact }: { impact: { items: ImpactItem[]; note: string; currency: string; data_display?: string } }) {
  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-white shadow-card" data-testid="business-impact">
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 px-5 py-3.5">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">Business impact of detected tracking issues</h3>
          <p className="mt-0.5 text-xs text-slate-500">What the open findings mean for revenue, payouts and partner reporting</p>
        </div>
        <span className="inline-flex items-center gap-1 text-[11px] text-slate-500" title={impact.note}>
          <Info className="h-3.5 w-3.5" />Computed from {impact.data_display ? impact.data_display.toLowerCase().replace(/^synthetic demo data$/, "synthetic tracking records") : "synthetic tracking records"} · {impact.currency}
        </span>
      </header>
      <div className="grid gap-px bg-slate-100 sm:grid-cols-2 xl:grid-cols-4">
        {impact.items.map((i) => (
          <Link key={i.key} to={i.link} className="group flex flex-col bg-white p-4 hover:bg-brand-50/40" data-testid={`impact-${i.key}`} title={i.detail}>
            <div className="flex items-start justify-between gap-2">
              <p className="text-xs font-medium text-slate-500">{i.label}</p>
              {i.kind === "estimate" && (
                <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-700 ring-1 ring-inset ring-amber-200">estimate</span>
              )}
            </div>
            <p className="mt-1.5 text-xl font-semibold tabular-nums text-slate-900">
              {i.kind === "estimate" ? "≈ " : ""}{i.value.toLocaleString()} <span className="text-sm font-normal text-slate-500">{i.unit}</span>
            </p>
            {i.money !== null && (
              <p className="text-sm tabular-nums text-slate-700">{money(i.money)} <span className="text-xs text-slate-400">{i.money_label}</span></p>
            )}
            <p className="mt-1.5 line-clamp-3 text-xs text-slate-500">{i.detail}</p>
            <span className="mt-auto inline-flex items-center gap-1 pt-2 text-xs font-medium text-brand-700 opacity-0 transition group-hover:opacity-100">
              Investigate <ArrowRight className="h-3 w-3" />
            </span>
          </Link>
        ))}
        {impact.items.length % 4 !== 0 && (
          <div className="flex flex-col justify-center bg-slate-50 p-4 text-xs text-slate-500" style={{ gridColumn: `span ${4 - (impact.items.length % 4)}` }}>
            <p className="font-medium text-slate-600">How these numbers are computed</p>
            <p className="mt-1">Measured values are sums of amounts stored on the affected records. The shortfall is an estimate (baseline CVR x recent clicks) and is never added to measured totals.</p>
          </div>
        )}
      </div>
    </section>
  );
}
