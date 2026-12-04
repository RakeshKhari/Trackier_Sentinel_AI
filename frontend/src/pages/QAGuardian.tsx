import { ExternalLink, Image as ImageIcon, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Card, ErrorState, PageHeader, Spinner, Stat, StatusPill, fmtDate } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { QAExecution } from "../types";

export default function QAGuardian() {
  const { can } = useAuth();
  const suites = useAsync(() => api.qaSuites(), []);
  const runs = useAsync(() => api.qaRuns(), []);
  const [runId, setRunId] = useState<string | null>(null);
  const tests = useAsync(() => (runId ? api.qaTests(runId) : Promise.resolve(null)), [runId]);
  const [err, setErr] = useState<Error | null>(null);
  const [starting, setStarting] = useState<string | null>(null);
  const running = runs.data?.items.some((r) => r.status === "running");

  useEffect(() => {
    if (!runId && runs.data?.items.length) setRunId(runs.data.items[0].run_id);
  }, [runs.data, runId]);

  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => { void runs.reload(); }, 3000);
    return () => clearInterval(t);
  }, [running, runs]);

  useEffect(() => { if (!running && runId) void tests.reload(); }, [running]); // eslint-disable-line react-hooks/exhaustive-deps

  async function start(suite: string) {
    setErr(null);
    setStarting(suite);
    try {
      const r = await api.qaRun(suite);
      setRunId(r.run_id);
      await runs.reload();
    } catch (e) { setErr(e as Error); } finally { setStarting(null); }
  }

  const header = runs.data?.items.find((r) => r.run_id === runId);
  const list = tests.data?.items || [];

  return (
    <div>
      <PageHeader title="QA Release Guardian" description="Runs predefined, approved test suites (Pytest + Playwright + API) against the local demo app or an explicitly authorized staging environment, then triages failures. Generated code is never executed and application config is never modified." />
      {err && <div className="mb-4"><ErrorState error={err} /></div>}
      {suites.error && <div className="mb-4"><ErrorState error={suites.error} onRetry={suites.reload} /></div>}
      {!can("analyst") && <p className="mb-4 text-xs text-amber-700">Viewer role: running suites requires the analyst role.</p>}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4" data-testid="qa-suites">
        {suites.data?.map((s) => (
          <Card key={s.key}>
            <p className="text-sm font-semibold text-slate-800">{s.name}</p>
            <p className="mt-1 text-xs text-slate-500">{s.description}</p>
            <p className="mt-2 truncate font-mono text-[11px] text-slate-400">target: {s.target}</p>
            <Button className="mt-3 w-full" variant="secondary" disabled={!can("analyst") || !!running} loading={starting === s.key} onClick={() => start(s.key)} data-testid={`run-${s.key}`}>
              <Play className="h-4 w-4" />Run suite
            </Button>
          </Card>
        ))}
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[320px_1fr]">
        <Card title="Runs">
          {runs.error ? <ErrorState error={runs.error} onRetry={runs.reload} /> : runs.loading && !runs.data ? <Spinner /> : !runs.data?.items.length ? <p className="text-sm text-slate-500">No runs yet. Start a suite above.</p> : (
            <ul className="space-y-1.5" data-testid="qa-runs">
              {runs.data.items.map((r) => (
                <li key={r.run_id}>
                  <button onClick={() => setRunId(r.run_id)} className={`w-full rounded-lg border p-2.5 text-left ${runId === r.run_id ? "border-brand-500 bg-brand-50/50" : "border-slate-200"}`}>
                    <div className="flex items-center justify-between"><span className="text-xs font-medium text-slate-800">{r.suite_name}</span><StatusPill status={r.status} /></div>
                    <p className="mt-1 text-[11px] text-slate-500">{fmtDate(r.started_at)} · {r.artifacts?.passed ?? 0}✓ {r.artifacts?.failed ?? 0}✗ {r.artifacts?.skipped ?? 0}⊘</p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <div className="min-w-0 space-y-4">
          {header && (
            <div className="grid grid-cols-2 gap-3 md:grid-cols-5" data-testid="qa-summary">
              <Stat label="Status" value={<StatusPill status={header.status} />} />
              <Stat label="Passed" value={header.artifacts?.passed ?? "—"} tone="good" />
              <Stat label="Failed" value={header.artifacts?.failed ?? "—"} tone={header.artifacts?.failed ? "bad" : "default"} />
              <Stat label="Skipped" value={header.artifacts?.skipped ?? "—"} />
              <Stat label="Duration" value={header.duration_ms ? `${(header.duration_ms / 1000).toFixed(1)}s` : "—"} />
            </div>
          )}
          {header?.artifacts?.allure_report && (
            <a href={header.artifacts.allure_report} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-700 underline" data-testid="allure-link">
              Open Allure report <ExternalLink className="h-3.5 w-3.5" />
            </a>
          )}
          {header?.status === "running" && <Spinner label="Suite running… results refresh automatically" />}
          {header?.error_message && <ErrorState error={new Error(header.error_message)} />}
          {list.length > 0 && (
            <Card title="Test results" testId="qa-tests">
              <ul className="divide-y divide-slate-100">
                {list.map((t) => <TestRow key={t.id} t={t} />)}
              </ul>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}

function TestRow({ t }: { t: QAExecution }) {
  const [open, setOpen] = useState(t.status === "failed" || t.status === "error");
  const [shot, setShot] = useState<string | null>(null);
  const [shotErr, setShotErr] = useState<string | null>(null);
  return (
    <li className="py-2.5">
      <button className="flex w-full items-center justify-between gap-2 text-left" onClick={() => setOpen(!open)}>
        <span className="min-w-0 truncate font-mono text-xs text-slate-700">{t.test_name.split("::").slice(-1)[0]}</span>
        <span className="flex flex-none items-center gap-2">
          {t.classification && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">{t.classification.replace(/_/g, " ")}</span>}
          <span className="text-[11px] tabular-nums text-slate-400">{t.duration_ms}ms</span>
          <StatusPill status={t.status} />
        </span>
      </button>
      {open && (t.explanation || t.error_message) && (
        <div className="mt-2 space-y-2 rounded-lg bg-slate-50 p-3 text-xs">
          {t.explanation && (
            <div>
              <p className="break-all font-semibold text-slate-800">{t.explanation.summary}</p>
              <p className="mt-1 text-slate-600"><span className="font-medium">Likely cause ({t.explanation.source === "claude" ? "Claude" : "deterministic triage"}):</span> {t.explanation.likely_cause}</p>
              <ul className="mt-1 list-disc pl-4 text-slate-600">{t.explanation.next_steps.map((s, i) => <li key={i}>{s}</li>)}</ul>
            </div>
          )}
          {t.stack_trace && <pre className="max-h-48 overflow-auto rounded bg-navy-900 p-2 text-[10px] text-slate-200">{t.stack_trace.slice(-2500)}</pre>}
          {shotErr && <p className="text-rose-600">{shotErr}</p>}
          {t.artifacts?.screenshot && (
            shot ? <img src={shot} alt="Failure screenshot" className="max-h-80 rounded border border-slate-200" /> :
              <Button variant="secondary" className="text-xs" onClick={async () => { try { setShot(await api.artifactUrl(t.artifacts.screenshot)); } catch (e) { setShotErr((e as Error).message); } }}><ImageIcon className="h-3.5 w-3.5" />Show screenshot</Button>
          )}
        </div>
      )}
    </li>
  );
}
