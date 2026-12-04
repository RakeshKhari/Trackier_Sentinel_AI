import { Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Card, DataTable, ErrorState, PageHeader, Spinner, fmtDate } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { TrackierIntegration } from "../components/TrackierIntegration";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";

const LABELS: Record<string, string> = {
  postback_delay_window_hours: "Postback delay window (hours)",
  attribution_window_days: "Attribution window (days)",
  txn_uniqueness_scope: "Transaction-ID uniqueness scope",
  recent_window_days: "Recent window (days)",
  baseline_window_days: "Baseline window (days)",
  cvr_drop_threshold_pct: "CVR drop threshold (%)",
  volume_change_threshold_pct: "Volume change threshold (%)",
  rejected_rate_threshold_pct: "Rejected rate threshold (%)",
  postback_failure_threshold_pct: "Postback failure threshold (%)",
  min_baseline_conversions: "Min. baseline conversions",
  spike_zscore: "Click spike robust z-score",
  ip_concentration_pct: "IP subnet concentration (%)",
  geo_concentration_pct: "Geo concentration (%)",
  ua_concentration_pct: "User-agent concentration (%)",
  min_click_to_conversion_seconds: "Min. click-to-conversion (s)",
  min_clicks_for_traffic_analysis: "Min. clicks for traffic analysis",
  revenue_tolerance: "Revenue tolerance (currency units)",
};

export default function Settings() {
  const { can, user } = useAuth();
  const s = useAsync(() => api.settings(), []);
  const audit = useAsync(() => (can("admin") ? api.auditLogs() : Promise.resolve(null)), []);
  const [t, setT] = useState<Record<string, any> | null>(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  useEffect(() => { if (s.data) setT(s.data.thresholds); }, [s.data]);

  async function save() {
    setSaving(true); setErr(null); setMsg(null);
    try { setT(await api.saveThresholds(t!)); setMsg("Thresholds saved. New investigations use these values."); audit.reload(); }
    catch (e) { setErr(e as Error); } finally { setSaving(false); }
  }

  if (s.loading) return <Spinner />;
  if (s.error) return <ErrorState error={s.error} onRetry={s.reload} />;
  const ai = s.data.ai;
  return (
    <div>
      <PageHeader title="Settings" description={`Tenant: ${user?.tenant_name}`} />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="AI runtime" testId="ai-settings">
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-slate-500">Effective mode</dt><dd className="font-semibold">{ai.mode === "claude" ? "Claude" : "Demo (deterministic)"}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Configured AI_MODE</dt><dd className="font-mono">{ai.configured_mode}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Provider</dt><dd>Anthropic Claude (only LLM)</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Model</dt><dd className="font-mono">{ai.model}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Effort</dt><dd className="font-mono">{ai.effort}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">API key configured</dt><dd>{ai.api_key_configured ? "yes (server-side, never exposed)" : "no"}</dd></div>
          </dl>
          <p className="mt-3 text-xs text-slate-500">Set ANTHROPIC_API_KEY (and optionally CLAUDE_MODEL) in the backend .env to enable Claude. Calculations, matching and reconciliation are always deterministic Python.</p>
        </Card>
        <Card title="Security" >
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-slate-500">Role</dt><dd className="uppercase">{user?.role}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">API rate limit</dt><dd>{s.data.security.rate_limit_default_per_minute}/min</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">AI/investigation limit</dt><dd>{s.data.security.rate_limit_ai_per_minute}/min</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Max upload</dt><dd>{Math.round(s.data.security.max_upload_bytes / 1024)} KB</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Session TTL</dt><dd>{s.data.security.token_ttl_minutes} min</dd></div>
          </dl>
        </Card>
        <Card title="Data & integrations">
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between gap-3"><dt className="text-slate-500">Data origin</dt><dd className="text-right" data-testid="data-origin">{s.data.data_source?.display ?? "Synthetic demo data"}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Integration mode</dt><dd>Read-only (GET allow-list)</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">QA target</dt><dd className="font-mono text-xs">{s.data.qa.base_url}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Staging authorized</dt><dd>{s.data.qa.staging_configured ? "yes" : "no"}</dd></div>
          </dl>
          <p className="mt-3 text-xs text-slate-500">{s.data.data_source?.type === "trackier"
            ? "Imported read-only from the Trackier Admin API v2; nothing is written back to Trackier."
            : "Synthetic tenant: no Trackier API is called. A Trackier tenant can be created with scripts/trackier_sync.py."}</p>
        </Card>
      </div>
      {can("admin") && <TrackierIntegration />}
      {t && (
        <Card className="mt-4" title="Detection thresholds" subtitle={can("admin") ? "Tenant-scoped; changes are audit-logged" : "Read-only (admin required to edit)"}>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" data-testid="thresholds-form">
            {Object.entries(t).map(([k, v]) => (
              <label key={k} className="block text-xs font-medium text-slate-600">
                <span className="mb-1 block">{LABELS[k] || k}</span>
                {k === "txn_uniqueness_scope" ? (
                  <select disabled={!can("admin")} value={v} onChange={(e) => setT({ ...t, [k]: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm">
                    {["advertiser", "campaign", "global", "none"].map((o) => <option key={o}>{o}</option>)}
                  </select>
                ) : (
                  <input type="number" step="any" disabled={!can("admin")} value={v} name={k} onChange={(e) => setT({ ...t, [k]: e.target.value === "" ? "" : Number(e.target.value) })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm disabled:bg-slate-50" />
                )}
              </label>
            ))}
          </div>
          {can("admin") && <Button className="mt-4" onClick={save} loading={saving} data-testid="save-thresholds"><Save className="h-4 w-4" />Save thresholds</Button>}
          {msg && <p className="mt-2 text-sm text-emerald-700">{msg}</p>}
          {err && <div className="mt-2"><ErrorState error={err} /></div>}
        </Card>
      )}
      {can("admin") && (
        <Card className="mt-4" title="Audit log" subtitle="Latest 15 events">
          {audit.data ? <DataTable rows={audit.data.items} columns={[
            { key: "created_at", label: "When", render: (r) => <span className="whitespace-nowrap text-xs">{fmtDate(r.created_at)}</span> },
            { key: "user", label: "User" },
            { key: "action", label: "Action", render: (r) => <span className="font-mono text-xs">{r.action}</span> },
            { key: "resource", label: "Resource", render: (r) => <span className="font-mono text-xs">{r.resource}</span> },
            { key: "outcome", label: "Outcome" },
          ]} /> : <Spinner />}
        </Card>
      )}
    </div>
  );
}
