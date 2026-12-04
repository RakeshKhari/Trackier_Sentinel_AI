import { Radar } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";
import { AXIS, ChartFrame, ChartTooltip, GRID, SERIES, STATUS, shortDay } from "../components/charts";
import { InvestigationView } from "../components/InvestigationView";
import { Button, Card, DataTable, EmptyState, ErrorState, Input, PageHeader, Select, Spinner, Stat, StatusPill } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { Investigation, TrafficReport } from "../types";

export default function TrafficIntelligence() {
  const { can } = useAuth();
  const campaigns = useAsync(() => api.campaigns({ page_size: 200 }), []);
  const pubs = useAsync(() => api.publishers(), []);
  const [search] = useSearchParams();
  const [f, setF] = useState({ campaign_id: search.get("campaign") || "", publisher_id: search.get("publisher") || "", start: "", end: "" });
  const [report, setReport] = useState<TrafficReport | null>(null);
  const [inv, setInv] = useState<Investigation | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);

  const params = () => ({ campaign_id: f.campaign_id || undefined, publisher_id: f.publisher_id || undefined,
    start: f.start ? `${f.start}T00:00:00` : undefined, end: f.end ? `${f.end}T23:59:59` : undefined });

  // Read-only report: available to every role, no persistence, no AI budget used.
  async function load() {
    if (f.start && f.end && f.start > f.end) { setErr(new Error("The start date must be before the end date.")); return; }
    setBusy(true);
    setErr(null);
    setInv(null);
    try { setReport(await api.trafficReport(params())); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  }

  // Explicit analyst action: records an investigation with an explanation.
  async function analyze() {
    if (f.start && f.end && f.start > f.end) { setErr(new Error("The start date must be before the end date.")); return; }
    setBusy(true);
    setErr(null);
    try {
      const r = await api.traffic(params());
      setReport(r.report);
      setInv(r.investigation);
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, []);

  const flagged = report?.segments.filter((s) => s.classification !== "Normal" && s.classification !== "Insufficient data") || [];
  const insufficient = report?.segments.filter((s) => s.classification === "Insufficient data") || [];
  return (
    <div>
      <PageHeader title="Traffic Intelligence" description="Rule-based and statistical traffic-quality signals per publisher × campaign. Classification is graded by the number of independent signals — a single signal never labels a publisher as high-risk." />
      <Card>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-[1fr_1fr_1fr_1fr_auto]">
          <Select label="Campaign" value={f.campaign_id} onChange={(e) => setF({ ...f, campaign_id: e.target.value })} data-testid="traffic-campaign"
            options={[{ value: "", label: "All" }, ...(campaigns.data?.items || []).map((c) => ({ value: c.campaign_id, label: `${c.campaign_id} · ${c.name}` }))]} />
          <Select label="Publisher" value={f.publisher_id} onChange={(e) => setF({ ...f, publisher_id: e.target.value })}
            options={[{ value: "", label: "All" }, ...(pubs.data || []).map((p) => ({ value: p.publisher_id, label: `${p.publisher_id} · ${p.name}` }))]} />
          <Input label="From" type="date" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} />
          <Input label="To" type="date" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} />
          <div className="flex items-end gap-2">
            <Button className="w-full" variant="secondary" onClick={load} loading={busy} data-testid="traffic-refresh"><Radar className="h-4 w-4" /><span className="whitespace-nowrap">Apply filters</span></Button>
            <Button className="w-full" onClick={analyze} loading={busy} disabled={!can("analyst")} data-testid="traffic-analyze" title={can("analyst") ? "" : "Requires the analyst role"}><span className="whitespace-nowrap">Investigate with AI</span></Button>
          </div>
        </div>
      </Card>
      {err && <div className="mt-4"><ErrorState error={err} /></div>}
      {busy && !report && <Spinner label="Analyzing click patterns…" />}
      {report && (
        <div className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
            <Stat label="Clicks" value={report.totals.clicks.toLocaleString()} />
            <Stat label="Unique IPs" value={(report.totals.unique_ips ?? 0).toLocaleString()} />
            <Stat label="Countries" value={report.totals.countries ?? 0} />
            <Stat label="High-risk" value={report.classification_counts["High-risk pattern"] ?? 0} tone={report.classification_counts["High-risk pattern"] ? "bad" : "good"} />
            <Stat label="Requires inv." value={report.classification_counts["Requires investigation"] ?? 0} tone={report.classification_counts["Requires investigation"] ? "warn" : "good"} />
            <Stat label="Unusual" value={report.classification_counts["Unusual"] ?? 0} />
          </div>
          <Card title="Flagged segments" subtitle="Every classification lists its supporting evidence" testId="traffic-segments">
            {report.totals.clicks === 0 ? <EmptyState title="No clicks in the selected window" description="Widen the date range or clear the filters." /> :
              flagged.length === 0 && insufficient.length === report.segments.length ? (
                <p className="text-sm text-slate-600" data-testid="traffic-insufficient">Not enough traffic to assess quality: every segment has fewer clicks than the configured minimum.</p>
              ) : flagged.length === 0 ? <p className="text-sm text-emerald-700">All segments with enough data are within normal thresholds{insufficient.length ? ` (${insufficient.length} segment(s) have too little data to assess)` : ""}.</p> : (
              <div className="space-y-3">
                {flagged.map((s) => (
                  <div key={`${s.publisher_id}-${s.campaign_id}`} className="rounded-lg border border-slate-200 p-3" data-testid="traffic-segment">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusPill status={s.classification} testId="segment-classification" />
                      <span className="text-sm font-semibold text-slate-800">{s.publisher_id} · {s.publisher_name}</span>
                      <span className="text-xs text-slate-500">on {s.campaign_id} · {s.clicks.toLocaleString()} clicks · {s.conversions} conversions</span>
                    </div>
                    <ul className="mt-2 grid gap-2 md:grid-cols-2">
                      {s.signals.map((x) => (
                        <li key={x.code} className="rounded-md bg-slate-50 p-2 text-xs">
                          <p className="font-medium text-slate-800">{x.title} <span className="font-mono text-[10px] text-slate-400">{x.code}</span></p>
                          <p className="text-slate-600">{x.detail}</p>
                        </li>
                      ))}
                    </ul>
                    <p className="mt-2 text-xs text-slate-500">{s.explanation}</p>
                  </div>
                ))}
              </div>
            )}
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Daily clicks" subtitle="Total clicks per day">
              <ChartFrame height={220}>
                <BarChart data={report.daily_clicks} barCategoryGap={2}>
                  <CartesianGrid stroke={GRID} vertical={false} />
                  <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
                  <YAxis tick={AXIS} tickLine={false} axisLine={false} width={40} />
                  <ChartTooltip />
                  <Bar dataKey="clicks" name="Clicks" fill={SERIES[0]} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ChartFrame>
            </Card>
            <Card title={`Hourly clicks on peak day (${report.hourly_clicks_peak_day[0]?.day ?? "—"})`}>
              <ChartFrame height={220}>
                <BarChart data={report.hourly_clicks_peak_day} barCategoryGap={2}>
                  <CartesianGrid stroke={GRID} vertical={false} />
                  <XAxis dataKey="hour" tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} interval={2} />
                  <YAxis tick={AXIS} tickLine={false} axisLine={false} width={40} />
                  <ChartTooltip />
                  <Bar dataKey="clicks" name="Clicks" fill={STATUS.serious} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ChartFrame>
            </Card>
            <Card title="Geo distribution" subtitle="Top countries by clicks">
              <ChartFrame height={240}>
                <BarChart data={report.countries} layout="vertical" barCategoryGap={4}>
                  <CartesianGrid stroke={GRID} horizontal={false} />
                  <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} />
                  <YAxis type="category" dataKey="country" interval={0} tick={AXIS} tickLine={false} axisLine={false} width={32} />
                  <ChartTooltip />
                  <Bar dataKey="clicks" name="Clicks" fill={SERIES[0]} radius={[0, 4, 4, 0]} />
                </BarChart>
              </ChartFrame>
            </Card>
            <Card title="User-agent families">
              <ChartFrame height={240}>
                <BarChart data={report.user_agents} layout="vertical" barCategoryGap={4}>
                  <CartesianGrid stroke={GRID} horizontal={false} />
                  <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} />
                  <YAxis type="category" dataKey="family" interval={0} tick={AXIS} tickLine={false} axisLine={false} width={100} />
                  <ChartTooltip />
                  <Bar dataKey="clicks" name="Clicks" fill={SERIES[0]} radius={[0, 4, 4, 0]} />
                </BarChart>
              </ChartFrame>
            </Card>
          </div>
          <Card title="IP distribution" subtitle="Top /24 subnets">
            <DataTable rows={report.ip_subnets} columns={[
              { key: "subnet", label: "Subnet", render: (r) => <span className="font-mono">{r.subnet}</span> },
              { key: "clicks", label: "Clicks" },
              { key: "share_pct", label: "Share", render: (r) => (
                <div className="flex items-center gap-2"><div className="h-1.5 w-32 rounded bg-slate-100"><div className="h-1.5 rounded bg-brand-500" style={{ width: `${Math.min(100, r.share_pct)}%` }} /></div><span className="tabular-nums text-xs">{r.share_pct}%</span></div>) },
            ]} />
          </Card>
          {inv && <InvestigationView inv={inv} compact />}
        </div>
      )}
    </div>
  );
}
