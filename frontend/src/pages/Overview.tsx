import { AlertTriangle, ArrowRight, Copy, MousePointerClick, Target, Webhook } from "lucide-react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, XAxis, YAxis } from "recharts";
import { AXIS, ChartFrame, ChartTooltip, GRID, SERIES, STATUS, shortDay } from "../components/charts";
import { BusinessImpact } from "../components/BusinessImpact";
import { Card, ErrorState, PageHeader, PageSkeleton, SeverityBadge, Stat, StatusPill } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";

const SEV_COLOR: Record<string, string> = { critical: STATUS.critical, high: STATUS.serious, medium: STATUS.warning, low: SERIES[0] };

export default function Overview() {
  const { data, error, loading, reload } = useAsync(() => api.overview(), []);
  if (loading) return <PageSkeleton label="Computing tracking intelligence from tracking records…" />;
  if (error || !data) return <ErrorState error={error || new Error("No data")} onRetry={reload} />;
  const k = data.kpis;
  const health = k.overall_tracking_health;
  return (
    <div>
      <PageHeader
        title="Tracking Intelligence Overview"
        description={<>Computed from {data.data_source?.display ?? data.data_origin} · window {data.data_window.start} → {data.data_window.end?.slice(0, 10)} (UTC)</>}
        actions={<Link to="/command-center" className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-brand-700">Ask Sentinel <ArrowRight className="h-4 w-4" /></Link>}
      />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8" data-testid="kpi-grid">
        <Stat label="Campaigns" value={k.campaigns_monitored} hint="monitored" testId="kpi-campaigns" />
        <Stat label="Clicks" value={k.clicks_analyzed.toLocaleString()} hint="analyzed" icon={<MousePointerClick className="h-4 w-4" />} testId="kpi-clicks" />
        <Stat label="Conversions" value={k.conversions_analyzed.toLocaleString()} hint="analyzed" icon={<Target className="h-4 w-4" />} testId="kpi-conversions" />
        <Stat label="Missing conv. alerts" value={k.missing_conversion_alerts} tone={k.missing_conversion_alerts ? "bad" : "good"} hint="unattributable postbacks" testId="kpi-missing" />
        <Stat label="Postback failures" value={k.postback_failures} tone={k.postback_failures ? "warn" : "good"} hint={`${k.advertiser_postbacks_rejected} adv · ${k.publisher_postbacks_failed} pub`} icon={<Webhook className="h-4 w-4" />} testId="kpi-postback-failures" />
        <Stat label="Duplicate txns" value={k.duplicate_transactions} tone={k.duplicate_transactions ? "bad" : "good"} icon={<Copy className="h-4 w-4" />} testId="kpi-duplicates" />
        <Stat label="Need investigation" value={k.campaigns_requiring_investigation} tone={k.campaigns_requiring_investigation ? "warn" : "good"} hint="campaigns" icon={<AlertTriangle className="h-4 w-4" />} testId="kpi-investigate" />
        <Stat label="Tracking health" value={health === null ? "—" : `${health}/100`} tone={health === null ? "default" : health >= 80 ? "good" : health >= 55 ? "warn" : "bad"} hint={health === null ? "not enough data to score" : "mean campaign score"} testId="kpi-health" />
      </div>

      {data.impact && <BusinessImpact impact={data.impact} />}

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Clicks per day" subtitle="All campaigns · daily reporting roll-up">
          <ChartFrame height={220}>
            <BarChart data={data.series} barCategoryGap={2}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis tick={AXIS} tickLine={false} axisLine={false} width={40} />
              <ChartTooltip />
              <Bar dataKey="clicks" name="Clicks" fill={SERIES[0]} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ChartFrame>
          <p className="mb-2 mt-4 text-xs font-medium text-slate-500">Conversions per day</p>
          <ChartFrame height={160}>
            <BarChart data={data.series} barCategoryGap={2}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis tick={AXIS} tickLine={false} axisLine={false} width={40} />
              <ChartTooltip />
              <Bar dataKey="conversions" name="Conversions" fill={SERIES[1]} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ChartFrame>
        </Card>
        <Card title={"Active alerts (" + data.alerts.length + ")"} subtitle="Highest severity first · click to investigate" testId="alerts-card">
          {data.alerts.length === 0 && <p className="py-6 text-center text-sm text-emerald-700" data-testid="no-alerts">No active alerts.</p>}
          <ul className="max-h-[400px] space-y-2.5 overflow-y-auto pr-1">
            {data.alerts.map((a: any, i: number) => (
              <li key={i}>
                <Link to={a.link} className="block rounded-lg border border-slate-200 p-2.5 hover:border-brand-500 hover:bg-brand-50/40">
                  <div className="flex items-center gap-2"><SeverityBadge severity={a.severity} /><span className="text-sm font-medium text-slate-800">{a.title}</span></div>
                  <p className="mt-1 line-clamp-2 text-xs text-slate-500">{a.detail}</p>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Campaign conversion rate" subtitle="Recent 7 days vs own 21-day baseline (%)">
          <ChartFrame height={260} legend={[{ label: "Baseline CVR", color: SERIES[0] }, { label: "Recent CVR", color: SERIES[1] }]}>
            <BarChart data={data.campaign_cvr} barGap={2}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="campaign_id" interval={0} tick={{ ...AXIS, fontSize: 10 }} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis tick={AXIS} tickLine={false} axisLine={false} width={32} unit="%" />
              <ChartTooltip unit="%" />
              <Bar dataKey="baseline_cvr_pct" name="Baseline CVR" fill={SERIES[0]} radius={[4, 4, 0, 0]} />
              <Bar dataKey="recent_cvr_pct" name="Recent CVR" fill={SERIES[1]} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ChartFrame>
        </Card>
        <Card title="Issue severity distribution" subtitle="Open findings across health, traffic, duplicates and postbacks">
          <ChartFrame height={260}>
            <BarChart data={data.severity_distribution} layout="vertical" barCategoryGap={8}>
              <CartesianGrid stroke={GRID} horizontal={false} />
              <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
              <YAxis type="category" dataKey="severity" tick={AXIS} tickLine={false} axisLine={false} width={64} />
              <ChartTooltip />
              <Bar dataKey="count" name="Findings" radius={[0, 4, 4, 0]} label={{ position: "right", fontSize: 11, fill: "#334155" }}>
                {data.severity_distribution.map((s: any) => <Cell key={s.severity} fill={SEV_COLOR[s.severity]} />)}
              </Bar>
            </BarChart>
          </ChartFrame>
        </Card>
        <Card title="Advertiser postback success" subtitle="% of advertiser postbacks accepted per day">
          <ChartFrame height={200}>
            <LineChart data={data.series}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis domain={[(min: number) => Math.max(0, Math.floor(Math.min(min, 90) - 5)), 100]} tick={AXIS} tickLine={false} axisLine={false} width={36} unit="%" />
              <ReferenceLine y={95} stroke="#94a3b8" strokeDasharray="4 4" label={{ value: "95% reference", position: "insideBottomRight", fontSize: 10, fill: "#64748b" }} />
              <ChartTooltip unit="%" />
              <Line type="monotone" dataKey="adv_postback_success_pct" name="Advertiser postback success" stroke={SERIES[0]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
            </LineChart>
          </ChartFrame>
        </Card>
        <Card title="Publisher postback success" subtitle="% of publisher notifications delivered per day">
          <ChartFrame height={200}>
            <LineChart data={data.series}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis domain={[(min: number) => Math.max(0, Math.floor(Math.min(min, 90) - 5)), 100]} tick={AXIS} tickLine={false} axisLine={false} width={36} unit="%" />
              <ReferenceLine y={95} stroke="#94a3b8" strokeDasharray="4 4" label={{ value: "95% reference", position: "insideBottomRight", fontSize: 10, fill: "#64748b" }} />
              <ChartTooltip unit="%" />
              <Line type="monotone" dataKey="pub_postback_success_pct" name="Publisher postback success" stroke={SERIES[2]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
            </LineChart>
          </ChartFrame>
        </Card>
        <Card className="lg:col-span-2" title="Anomaly signal trend" subtitle="Daily rejected advertiser postbacks + failed publisher postbacks">
          <ChartFrame height={180}>
            <BarChart data={data.series} barCategoryGap={2}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="day" tickFormatter={shortDay} minTickGap={24} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
              <YAxis tick={AXIS} tickLine={false} axisLine={false} width={32} allowDecimals={false} />
              <ChartTooltip />
              <Bar dataKey="anomaly_signals" name="Postback anomaly signals" fill={STATUS.serious} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ChartFrame>
        </Card>
      </div>

      <Card className="mt-4" title="Campaign status">
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
          {data.campaign_cvr.map((c: any) => (
            <Link key={c.campaign_id} to={`/campaigns?c=${c.campaign_id}`} className="rounded-lg border border-slate-200 p-3 hover:border-brand-500">
              <div className="flex items-center justify-between"><span className="font-mono text-xs font-semibold">{c.campaign_id}</span><StatusPill status={c.status} /></div>
              <p className="mt-1 truncate text-xs text-slate-500">{c.name}</p>
              <p className="mt-1 text-sm font-semibold text-slate-800">{c.health_score === null ? "—" : `${c.health_score}/100`}</p>
            </Link>
          ))}
        </div>
      </Card>
    </div>
  );
}
