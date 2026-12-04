import { Database, Download, FileUp, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";
import { AXIS, ChartFrame, ChartTooltip, GRID, SERIES } from "../components/charts";
import { InvestigationView } from "../components/InvestigationView";
import { Button, Card, DataTable, ErrorState, PageHeader, Select, Spinner, Stat, fmtDate } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { ReconRun } from "../types";

const MAX = 2 * 1024 * 1024;

export default function Reconciliation() {
  const { can } = useAuth();
  const [adv, setAdv] = useState<File | null>(null);
  const [plat, setPlat] = useState<File | null>(null);
  const [run, setRun] = useState<ReconRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<(Error & { details?: string[] }) | null>(null);
  const [category, setCategory] = useState("");
  const runs = useAsync(() => api.reconRuns(), []);
  const [params, setParams] = useSearchParams();
  const autoRun = useRef(false);
  useEffect(() => {
    if (params.get("sample") === "1" && !autoRun.current && can("analyst")) {
      autoRun.current = true;
      setParams({}, { replace: true });
      void execute(true);
    }
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps

  function pick(set: (f: File | null) => void) {
    return (e: React.ChangeEvent<HTMLInputElement>) => {
      const f = e.target.files?.[0] || null;
      setErr(null);
      if (f && !f.name.toLowerCase().endsWith(".csv")) { setErr(new Error("Only .csv files are accepted")); set(null); return; }
      if (f && f.size > MAX) { setErr(new Error("File exceeds the 2 MB limit")); set(null); return; }
      set(f);
    };
  }

  async function execute(sample: boolean) {
    setBusy(true);
    setErr(null);
    const form = new FormData();
    if (sample) form.append("use_sample", "true");
    else { form.append("advertiser_file", adv as File); form.append("platform_file", plat as File); }
    try {
      const r = await api.runReconciliation(form);
      setRun(r);
      setCategory("");
      setRpage(1);
      runs.reload();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  }

  async function safeDownload(fn: () => Promise<void>) {
    setErr(null);
    try { await fn(); } catch (e) { setErr(e as Error); }
  }

  async function openRun(id: string) {
    setErr(null);
    setBusy(true);
    try { setRun(await api.reconRun(id)); setCategory(""); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  }

  const [rpage, setRpage] = useState(1);
  const PRIORITY = ["missing_click_id", "unmatched_click_id", "postback_rejected_auth", "duplicate_transaction", "revenue_mismatch", "payout_mismatch",
    "campaign_mismatch", "publisher_mismatch", "delayed", "unmatched_transaction", "unknown", "platform_only", "rejected", "pending", "status_mismatch"];
  const items = (run?.items.filter((i) => !category || i.category === category) || [])
    .slice().sort((a, b) => PRIORITY.indexOf(a.category) - PRIORITY.indexOf(b.category));
  const PER = 25;
  const pageItems = items.slice((rpage - 1) * PER, rpage * PER);
  const cats = run ? [...run.summary.breakdown, ...run.summary.findings].filter((b) => b.count) : [];

  return (
    <div>
      <PageHeader title="Conversion Reconciliation" description="Match the advertiser's conversion report against platform conversions by transaction ID. Every discrepancy unit is assigned exactly one evidence-backed reason; differences are never assumed to be application defects." />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <Card title="Upload datasets" subtitle="CSV · UTF-8 · max 2 MB each · validated server-side">
          <div className="grid gap-3 sm:grid-cols-2">
            {[["Advertiser conversions", adv, setAdv, "adv-file", "transaction_id, revenue (+ click_id, campaign_id, publisher_id, status, payout, conversion_time)"],
              ["Platform conversions", plat, setPlat, "plat-file", "transaction_id, status, revenue (+ conversion_id, click_id, campaign_id, publisher_id, payout, conversion_time, recorded_at)"]].map(([label, file, set, tid, cols]) => (
              <label key={tid as string} className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 p-5 text-center hover:border-brand-500">
                <FileUp className="h-6 w-6 text-slate-400" />
                <span className="mt-2 text-sm font-medium text-slate-700">{label as string}</span>
                <span className="mt-1 text-xs text-slate-500">{file ? (file as File).name : "Choose CSV"}</span>
                <span className="mt-2 text-[10px] text-slate-400">{cols as string}</span>
                <input type="file" accept=".csv,text/csv" className="sr-only" data-testid={tid as string} onChange={pick(set as (f: File | null) => void)} />
              </label>
            ))}
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button onClick={() => execute(false)} disabled={!adv || !plat || !can("analyst")} loading={busy} data-testid="run-reconciliation"><Play className="h-4 w-4" />Run reconciliation</Button>
            <Button variant="secondary" onClick={() => execute(true)} disabled={!can("analyst")} loading={busy} data-testid="run-sample"><Database className="h-4 w-4" />Use synthetic sample datasets</Button>
          </div>
          <div className="mt-3 flex flex-wrap gap-3 text-xs">
            <button className="inline-flex items-center gap-1 text-brand-700 underline" onClick={() => safeDownload(() => api.downloadSample("advertiser"))}><Download className="h-3 w-3" />Sample advertiser CSV</button>
            <button className="inline-flex items-center gap-1 text-brand-700 underline" onClick={() => safeDownload(() => api.downloadSample("platform"))}><Download className="h-3 w-3" />Sample platform CSV</button>
          </div>
          {!can("analyst") && <p className="mt-3 text-xs text-amber-700">Viewer role: running reconciliations requires the analyst role. You can open previous runs and download reports.</p>}
          {err && <div className="mt-3"><ErrorState error={err} /></div>}
        </Card>
        <Card title="Previous runs">
          {runs.error ? <ErrorState error={runs.error} onRetry={runs.reload} /> : runs.loading ? <Spinner /> : (
            <DataTable rows={runs.data?.items || []} empty="No reconciliation runs yet" onRowClick={(r) => openRun(r.id)} testId="recon-runs" columns={[
              { key: "created_at", label: "When", render: (r) => <span className="text-xs">{fmtDate(r.created_at)}</span> },
              { key: "source", label: "Source" },
              { key: "advertiser_unique_transactions", label: "Adv. txns" },
              { key: "discrepancy", label: "Gap" },
            ]} />
          )}
        </Card>
      </div>

      {busy && !run && <Spinner label="Reconciling…" />}
      {run && (
        <div className="mt-4 space-y-4" data-testid="recon-result">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Advertiser conversions" value={run.summary.advertiser_unique_transactions.toLocaleString()} hint={`${run.summary.advertiser_rows} rows`} testId="recon-adv" />
            <Stat label="Platform rows" value={run.summary.platform_rows.toLocaleString()} hint={`${run.summary.platform_approved_rows} approved`} />
            <Stat label="Matched approved" value={run.summary.matched_approved.toLocaleString()} tone="good" testId="recon-matched" />
            <Stat label="Discrepancy" value={run.summary.discrepancy.toLocaleString()} hint={`${run.summary.discrepancy_pct}% of advertiser`} tone={run.summary.discrepancy ? "bad" : "good"} testId="recon-discrepancy" />
            <Stat label="Revenue diff (matched)" value={`$${run.summary.revenue_difference_total}`} />
            <Stat label="Payout diff (matched)" value={`$${run.summary.payout_difference_total}`} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Discrepancy breakdown" subtitle="Each unmatched advertiser conversion has exactly one reason (sums to the discrepancy)">
              <ChartFrame height={260}>
                <BarChart data={run.summary.breakdown} layout="vertical" barCategoryGap={4}>
                  <CartesianGrid stroke={GRID} horizontal={false} />
                  <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
                  <YAxis type="category" dataKey="label" interval={0} tick={AXIS} tickLine={false} axisLine={false} width={200} />
                  <ChartTooltip />
                  <Bar dataKey="count" name="Transactions" fill={SERIES[1]} radius={[0, 4, 4, 0]} label={{ position: "right", fontSize: 11, fill: "#334155" }} />
                </BarChart>
              </ChartFrame>
            </Card>
            <Card title="Additional findings" subtitle="Non-exclusive observations on matched / platform rows">
              <ul className="divide-y divide-slate-100 text-sm" data-testid="recon-findings">
                {run.summary.findings.map((f) => (
                  <li key={f.key} className="flex items-center justify-between py-2">
                    <span className="text-slate-700">{f.label}</span>
                    <span className={`font-semibold tabular-nums ${f.count ? "text-rose-600" : "text-slate-400"}`}>{f.count}</span>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
          <Card title={`Discrepancy report (${items.length})`} action={
            <div className="flex gap-2">
              <Select value={category} onChange={(e) => { setCategory(e.target.value); setRpage(1); }} aria-label="Filter category" className="py-1 text-xs" data-testid="recon-filter"
                options={[{ value: "", label: "All categories" }, ...cats.map((c) => ({ value: c.key, label: `${c.label} (${c.count})` }))]} />
              <Button variant="secondary" className="text-xs" onClick={() => safeDownload(() => api.downloadReport(run.id))} data-testid="download-report"><Download className="h-3.5 w-3.5" />CSV report</Button>
            </div>}>
            <DataTable rows={pageItems} testId="recon-items" columns={[
              { key: "transaction_id", label: "Transaction", render: (r) => <span className="font-mono text-xs">{r.transaction_id}</span> },
              { key: "label", label: "Category" },
              { key: "kind", label: "Kind" },
              { key: "detail", label: "Detail", render: (r) => <span className="text-xs">{r.detail}</span> },
            ]} />
            <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
              <span>Rows {items.length ? (rpage - 1) * PER + 1 : 0}–{Math.min(rpage * PER, items.length)} of {items.length} · highest-signal categories first</span>
              <div className="flex gap-1">
                <Button variant="secondary" className="px-2 py-1 text-xs" disabled={rpage <= 1} onClick={() => setRpage(rpage - 1)}>Prev</Button>
                <Button variant="secondary" className="px-2 py-1 text-xs" disabled={rpage * PER >= items.length} onClick={() => setRpage(rpage + 1)}>Next</Button>
              </div>
            </div>
          </Card>
          {run.investigation && <InvestigationView inv={run.investigation} compact />}
        </div>
      )}
    </div>
  );
}
