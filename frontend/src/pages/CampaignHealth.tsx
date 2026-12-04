import { Search, Stethoscope } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, XAxis, YAxis } from "recharts";
import { AXIS, ChartFrame, ChartTooltip, GRID, SERIES, shortDay } from "../components/charts";
import { InvestigationView } from "../components/InvestigationView";
import { Button, Card, ErrorState, Input, PageHeader, Select, SeverityBadge, Spinner, Stat, StatusPill } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { Investigation } from "../types";

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v}%`);

export default function CampaignHealth() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const list = useAsync(() => api.campaigns({ q, status, page_size: 200 }), [q, status]);
  const selected = params.get("c") || "";
  const health = useAsync(() => (selected ? api.campaignHealth(selected) : Promise.resolve(null)), [selected]);
  const [inv, setInv] = useState<Investigation | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);

  useEffect(() => { setInv(null); setErr(null); }, [selected]);
  const detailRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!list.data) return;
    const ids = list.data.items.map((c) => c.campaign_id);
    // keep the detail panel consistent with the filtered list
    if ((!selected || !ids.includes(selected)) && (q || status || !selected)) {
      if (ids.length) setParams({ c: ids[0] }, { replace: true });
      else if (selected) setParams({}, { replace: true });
    }
  }, [list.data, selected, setParams, q, status]);
  useEffect(() => {
    if (selected && window.innerWidth < 1280) detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [selected]);

  async function investigate() {
    setBusy(true);
    setErr(null);
    try { setInv(await api.investigateCampaign(selected)); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  }

  const h = health.data;
  return (
    <div>
      <PageHeader title="Campaign Health" description="Each campaign is compared with its own historical baseline using configurable thresholds and significance tests." />
      <div className="grid gap-4 xl:grid-cols-[340px_1fr]">
        <Card title="Campaigns" action={<span className="text-xs text-slate-400">{list.data?.total ?? 0}</span>}>
          <div className="mb-3 grid grid-cols-2 gap-2">
            <Input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search campaigns" data-testid="campaign-search" />
            <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter" data-testid="campaign-status-filter"
              options={[{ value: "", label: "All statuses" }, { value: "critical", label: "Critical" }, { value: "warning", label: "Warning" }, { value: "healthy", label: "Healthy" }, { value: "insufficient_data", label: "Insufficient data" }]} />
          </div>
          {list.error ? <ErrorState error={list.error} onRetry={list.reload} /> : list.loading && !list.data ? <Spinner /> : (
            <ul className="space-y-1.5" data-testid="campaign-list">
              {list.data?.items.map((c) => (
                <li key={c.campaign_id}>
                  <button onClick={() => setParams({ c: c.campaign_id })} data-testid={`campaign-${c.campaign_id}`}
                    className={`w-full rounded-lg border p-2.5 text-left transition ${selected === c.campaign_id ? "border-brand-500 bg-brand-50/60" : "border-slate-200 hover:border-slate-300"}`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold text-slate-800">{c.campaign_id}</span>
                      <span className="flex items-center gap-2"><span className="text-xs font-semibold tabular-nums text-slate-700">{c.health_score ?? "—"}</span><StatusPill status={c.status} /></span>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-slate-500">{c.name}</p>
                    {c.top_anomaly && <p className="mt-1 truncate text-[11px] text-rose-600">{c.top_anomaly}</p>}
                  </button>
                </li>
              ))}
              {!list.data?.items.length && <p className="py-6 text-center text-xs text-slate-500">No campaigns match.</p>}
            </ul>
          )}
        </Card>

        <div className="min-w-0 space-y-4" ref={detailRef}>
          {health.loading && <Spinner />}
          {health.error && <ErrorState error={health.error} onRetry={health.reload} />}
          {h && (
            <>
              <Card>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="font-mono text-xs text-slate-500">{h.campaign_id} · {h.advertiser_id} {h.advertiser_name} · {h.payout_model}</p>
                    <h2 className="text-lg font-semibold text-slate-900" data-testid="campaign-title">{h.name}</h2>
                    <p className="text-xs text-slate-500">Publishers: {h.assigned_publishers.join(", ")} · recent {h.window.recent_start} → {h.window.end} vs baseline from {h.window.baseline_start}</p>
                  </div>
                  <div className="flex items-center gap-3">
                    <div className="text-right"><p className="text-3xl font-semibold tabular-nums" data-testid="health-score">{h.health_score ?? "—"}</p><p className="text-xs text-slate-500">{h.health_score === null ? "not enough data" : "health score"}</p></div>
                    <StatusPill status={h.status} testId="health-status" />
                  </div>
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-3"><Button onClick={investigate} loading={busy} disabled={!can("analyst")} data-testid="campaign-investigate"><Stethoscope className="h-4 w-4" />Investigate with AI</Button>
                  {!can("analyst") && <span className="text-xs text-amber-700">Viewer role: AI investigations require the analyst role.</span>}</div>
              </Card>

              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-6" data-testid="campaign-kpis">
                <Stat label="Clicks" value={h.totals.clicks.toLocaleString()} />
                <Stat label="Conversions" value={h.totals.conversions} hint={`${h.totals.approved} appr · ${h.totals.pending} pend · ${h.totals.rejected} rej`} />
                <Stat label="CVR" value={pct(h.totals.cvr_pct)} hint={`recent ${pct(h.recent.cvr_pct)} · base ${pct(h.baseline.cvr_pct)}`} tone={h.anomalies.some((a) => a.code === "CVR_DECLINE") ? "bad" : "default"} />
                <Stat label="Revenue" value={`$${Number(h.totals.revenue).toLocaleString()}`} hint={`payout $${Number(h.totals.payout).toLocaleString()}`} />
                <Stat label="EPC" value={h.totals.epc ? `$${Number(h.totals.epc).toFixed(3)}` : "—"} hint={h.totals.epc ? "revenue / click" : "insufficient clicks"} />
                <Stat label="Postback success" value={pct(h.totals.advertiser_postback_success_pct)} hint={`publisher ${pct(h.totals.publisher_postback_success_pct)}`} />
              </div>

              <Card title={`Anomalies (${h.anomalies.length})`} testId="anomaly-list">
                {h.status === "insufficient_data" ? <p className="text-sm text-slate-600">Not enough data to establish a baseline ({h.totals.clicks} clicks) — anomaly detection is not meaningful yet.</p>
                  : h.anomalies.length === 0 ? <p className="text-sm text-emerald-700">No anomalies — campaign is performing within its own baseline.</p> : (
                  <ul className="space-y-3">
                    {h.anomalies.map((a) => (
                      <li key={a.code} className="rounded-lg border border-slate-200 p-3" data-testid={`anomaly-${a.code}`}>
                        <div className="flex flex-wrap items-center gap-2"><SeverityBadge severity={a.severity} /><span className="text-sm font-semibold text-slate-800">{a.title}</span>
                          {a.first_observed && <span className="text-xs text-slate-500">first observed {a.first_observed}</span>}</div>
                        <p className="mt-1 text-sm text-slate-600">{a.description}</p>
                        {a.explanations.length > 0 && <ul className="mt-1 list-disc pl-5 text-xs text-slate-600">{a.explanations.map((e, i) => <li key={i}>{e}</li>)}</ul>}
                        {a.next_steps.length > 0 && <p className="mt-1 text-xs text-brand-700">Next: {a.next_steps.join(" · ")}</p>}
                      </li>
                    ))}
                  </ul>
                )}
              </Card>

              <div className="grid gap-4 lg:grid-cols-2">
                <Card title="Clicks per day">
                  <ChartFrame height={200}>
                    <BarChart data={h.daily} barCategoryGap={2}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
                      <YAxis tick={AXIS} tickLine={false} axisLine={false} width={36} />
                      <ReferenceArea x1={h.window.recent_start} x2={h.window.end} fill="#f1f5f9" />
                      <ChartTooltip />
                      <Bar dataKey="clicks" name="Clicks" fill={SERIES[0]} radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ChartFrame>
                </Card>
                <Card title="Conversions per day">
                  <ChartFrame height={200}>
                    <BarChart data={h.daily} barCategoryGap={2}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
                      <YAxis tick={AXIS} tickLine={false} axisLine={false} width={36} allowDecimals={false} />
                      <ReferenceArea x1={h.window.recent_start} x2={h.window.end} fill="#f1f5f9" />
                      <ChartTooltip />
                      <Bar dataKey="conversions" name="Conversions" fill={SERIES[1]} radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ChartFrame>
                </Card>
                <Card title="Conversion rate trend" subtitle="Daily CVR (%) · dashed = baseline · shaded = recent window">
                  <ChartFrame height={200}>
                    <LineChart data={h.daily}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
                      <YAxis tick={AXIS} tickLine={false} axisLine={false} width={36} unit="%" />
                      <ReferenceArea x1={h.window.recent_start} x2={h.window.end} fill="#f1f5f9" />
                      {h.baseline.cvr_pct !== null && <ReferenceLine y={h.baseline.cvr_pct} stroke="#64748b" strokeDasharray="4 4" />}
                      <ChartTooltip unit="%" />
                      <Line type="monotone" dataKey="cvr_pct" name="CVR" stroke={SERIES[0]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                    </LineChart>
                  </ChartFrame>
                </Card>
                <Card title="Revenue and payout per day" subtitle="USD">
                  <ChartFrame height={200} legend={[{ label: "Revenue", color: SERIES[0] }, { label: "Payout", color: SERIES[2] }]}>
                    <LineChart data={h.daily}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
                      <YAxis tick={AXIS} tickLine={false} axisLine={false} width={44} />
                      <ChartTooltip />
                      <Line type="monotone" dataKey="revenue" name="Revenue" stroke={SERIES[0]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                      <Line type="monotone" dataKey="payout" name="Payout" stroke={SERIES[2]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                    </LineChart>
                  </ChartFrame>
                </Card>
              </div>
              {err && <ErrorState error={err} />}
              {busy && <Spinner label="Investigating campaign…" />}
              {inv && <InvestigationView inv={inv} />}
            </>
          )}
          {!h && !health.loading && !health.error && <Card><p className="flex items-center gap-2 py-8 text-sm text-slate-500"><Search className="h-4 w-4" />Select a campaign.</p></Card>}
        </div>
      </div>
    </div>
  );
}
