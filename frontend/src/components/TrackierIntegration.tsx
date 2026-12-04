import { CheckCircle2, CircleAlert, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { Button, Card, ErrorState, fmtDate } from "./ui";

/** Admin-only: status of the READ-ONLY Trackier import and a manual re-sync. Never shows the API key. */
export function TrackierIntegration() {
  const st = useAsync(() => api.trackierStatus(), []);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);

  useEffect(() => {
    if (!st.data?.sync_running) return;
    const t = setInterval(() => { void st.reload(); }, 4000);
    return () => clearInterval(t);
  }, [st.data?.sync_running]); // eslint-disable-line react-hooks/exhaustive-deps

  async function sync() {
    setBusy(true);
    setErr(null);
    try { await api.trackierSync(7); await st.reload(); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  }

  if (st.error) return <Card title="Trackier integration"><ErrorState error={st.error} onRetry={st.reload} /></Card>;
  const d = st.data;
  if (!d) return null;
  const counts: Record<string, number> = d.sync?.counts || {};
  return (
    <Card className="mt-4" title="Trackier integration (read-only)" testId="trackier-integration"
      subtitle="Trackier Admin API v2 · GET-only allow-list · nothing is written to Trackier"
      action={d.tenant_is_trackier && <Button variant="secondary" className="text-xs" onClick={sync} loading={busy || d.sync_running} disabled={!d.api_key_configured}><RefreshCw className="h-3.5 w-3.5" />Sync last 7 days</Button>}>
      <div className="grid gap-4 lg:grid-cols-3">
        <dl className="space-y-2 text-sm">
          <Row k="Network" v={d.network} />
          <Row k="API key on server" v={d.api_key_configured ? <span className="inline-flex items-center gap-1 text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" />configured (hidden)</span>
            : <span className="inline-flex items-center gap-1 text-amber-700"><CircleAlert className="h-3.5 w-3.5" />not configured</span>} />
          <Row k="This tenant" v={d.tenant_is_trackier ? "Trackier import" : "Synthetic demo data"} />
          <Row k="Last sync" v={d.data_source?.last_sync_at ? fmtDate(d.data_source.last_sync_at) : "never"} />
          <Row k="Status" v={d.sync_running ? "running…" : d.data_source?.last_sync_status || "—"} />
          {d.data_source?.window_start && <Row k="Window" v={`${d.data_source.window_start.slice(0, 10)} → ${d.data_source.window_end?.slice(0, 10)}`} />}
        </dl>
        <div className="text-sm">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Imported</p>
          {Object.keys(counts).length ? (
            <ul className="mt-1 space-y-0.5 text-slate-700">{Object.entries(counts).map(([k, v]) => <li key={k} className="flex justify-between gap-2"><span>{k.replace(/_/g, " ")}</span><span className="tabular-nums">{v.toLocaleString()}</span></li>)}</ul>
          ) : <p className="mt-1 text-slate-500">Nothing imported into this tenant yet.</p>}
          {(d.sync?.warnings || []).map((w: string) => <p key={w} className="mt-2 text-xs text-amber-700">{w}</p>)}
        </div>
        <div className="text-xs text-slate-600">
          {d.sync?.unknown_fields?.length > 0 && (
            <>
              <p className="font-semibold uppercase tracking-wide text-slate-500">Not available from the API (reported as unknown)</p>
              <ul className="mt-1 list-disc pl-4">{d.sync.unknown_fields.map((f: string) => <li key={f}>{f}</li>)}</ul>
            </>
          )}
          {!d.tenant_is_trackier && (
            <ol className="list-decimal space-y-1 pl-4" data-testid="trackier-setup">
              <li>Trackier panel → Automation → API: copy the Global API Key and whitelist this server's IP.</li>
              <li>Put it in the backend <code>.env</code> as <code>TRACKIER_API_KEY=…</code> (never in chat or git).</li>
              <li>Run <code>.venv/bin/python scripts/trackier_sync.py --check</code>, then <code>--days 7 --admin-email you@company.com</code>.</li>
              <li>Sign in with that account to work on the imported tenant.</li>
            </ol>
          )}
        </div>
      </div>
      {err && <div className="mt-3"><ErrorState error={err} /></div>}
    </Card>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="flex justify-between gap-3"><dt className="text-slate-500">{k}</dt><dd className="text-right">{v}</dd></div>;
}
