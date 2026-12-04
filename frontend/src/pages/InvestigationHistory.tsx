import { MessageSquare } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { InvestigationView } from "../components/InvestigationView";
import { Button, Card, DataTable, ErrorState, Input, PageHeader, Select, SeverityBadge, Spinner, fmtDate } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { Investigation } from "../types";

const INTENTS = ["ATTRIBUTION_INVESTIGATION", "POSTBACK_VALIDATION", "CAMPAIGN_HEALTH", "TRAFFIC_ANOMALY", "CONVERSION_RECONCILIATION", "QA_FAILURE_ANALYSIS", "GENERAL_HELP"];

export default function InvestigationHistory() {
  const [q, setQ] = useState("");
  const [intent, setIntent] = useState("");
  const [severity, setSeverity] = useState("");
  const [page, setPage] = useState(1);
  const list = useAsync(() => api.investigations({ q, intent, severity, page, page_size: 15 }), [q, intent, severity, page]);
  const [selected, setSelected] = useState<Investigation | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [detailErr, setDetailErr] = useState<Error | null>(null);
  async function open(id: string) {
    setLoadingDetail(true);
    setDetailErr(null);
    try { setSelected(await api.investigation(id)); } catch (e) { setSelected(null); setDetailErr(e as Error); } finally { setLoadingDetail(false); }
  }

  return (
    <div>
      <PageHeader title="Investigation History" description="Audit trail of every investigation: query, routed workflow, evidence, AI source and outcome." />
      <Card>
        <div className="mb-3 grid gap-2 md:grid-cols-3">
          <Input placeholder="Search query, title or entity…" value={q} onChange={(e) => { setPage(1); setQ(e.target.value); }} data-testid="history-search" aria-label="Search" />
          <Select value={intent} onChange={(e) => { setPage(1); setIntent(e.target.value); }} aria-label="Intent" options={[{ value: "", label: "All intents" }, ...INTENTS.map((i) => ({ value: i, label: i.replace(/_/g, " ").toLowerCase() }))]} />
          <Select value={severity} onChange={(e) => { setPage(1); setSeverity(e.target.value); }} aria-label="Severity" options={[{ value: "", label: "All severities" }, ...["critical", "high", "medium", "low", "info"].map((s) => ({ value: s, label: s }))]} />
        </div>
        {list.error ? <ErrorState error={list.error} onRetry={list.reload} /> : list.loading && !list.data ? <Spinner /> : (
          <>
            <DataTable testId="history-table" rows={list.data?.items || []} empty="No investigations yet — run one from the AI Command Center." onRowClick={(r) => open(r.id)}
              columns={[
                { key: "created_at", label: "When", render: (r) => <span className="whitespace-nowrap text-xs">{fmtDate(r.created_at)}</span> },
                { key: "query", label: "Query", render: (r) => <span className="line-clamp-1 text-xs">{r.query}</span> },
                { key: "intent", label: "Intent", render: (r) => <span className="text-[11px] text-slate-500">{r.intent}</span> },
                { key: "entity_id", label: "Entity", render: (r) => <span className="font-mono text-xs">{r.entity_id || "—"}</span> },
                { key: "severity", label: "Severity", render: (r) => <SeverityBadge severity={r.severity} /> },
                { key: "ai_source", label: "AI", render: (r) => <span className="text-xs">{r.ai_source}</span> },
                { key: "conversation_id", label: "", render: (r) => r.conversation_id ? <Link onClick={(e) => e.stopPropagation()} to={`/command-center?conversation=${r.conversation_id}`} title="Open conversation" className="text-brand-600"><MessageSquare className="h-4 w-4" /></Link> : null },
              ]} />
            <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
              <span>{list.data?.total} investigations</span>
              <div className="flex gap-1">
                <Button variant="secondary" className="px-2 py-1 text-xs" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</Button>
                <Button variant="secondary" className="px-2 py-1 text-xs" disabled={!list.data || page * 15 >= list.data.total} onClick={() => setPage(page + 1)}>Next</Button>
              </div>
            </div>
          </>
        )}
      </Card>
      <div className="mt-4">
        {loadingDetail && <Spinner />}
        {detailErr && <ErrorState error={detailErr} />}
        {selected && !loadingDetail && (
          <>
            <p className="mb-2 text-xs text-slate-500">Query: <span className="font-medium text-slate-700">{selected.query}</span></p>
            <InvestigationView inv={selected} />
          </>
        )}
      </div>
    </div>
  );
}
