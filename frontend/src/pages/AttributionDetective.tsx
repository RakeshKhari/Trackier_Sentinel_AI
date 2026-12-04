import { Search } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { InvestigationView } from "../components/InvestigationView";
import { Button, Card, DataTable, ErrorState, Input, PageHeader, Select, Spinner, fmtDate } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { Investigation } from "../types";

export default function AttributionDetective() {
  const { can } = useAuth();
  const [clickId, setClickId] = useState("");
  const [txn, setTxn] = useState("");
  const [filters, setFilters] = useState({ campaign_id: "", publisher_id: "", start: "", end: "", outcome: "" });
  const [page, setPage] = useState(1);
  const [inv, setInv] = useState<Investigation | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const campaigns = useAsync(() => api.campaigns({ page_size: 200 }), []);
  const pubs = useAsync(() => api.publishers(), []);
  const clicks = useAsync(() => api.searchClicks({ ...filters, start: filters.start ? `${filters.start}T00:00:00` : undefined,
    end: filters.end ? `${filters.end}T23:59:59` : undefined, page, page_size: 10 }), [filters, page]);

  const suggestions = useAsync(() => api.suggestions(), []);
  const [params, setParams] = useSearchParams();
  const autoRun = useRef(false);
  useEffect(() => {
    const c = params.get("click");
    if (c && !autoRun.current) {
      autoRun.current = true;
      setClickId(c);
      setParams({}, { replace: true });
      void investigate({ click_id: c });
    }
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps

  async function investigate(body: { click_id?: string; transaction_id?: string; campaign_id?: string; publisher_id?: string }) {
    setBusy(true);
    setErr(null);
    setInv(null); // never show a previous result next to a new error
    try {
      if (!can("analyst")) {
        // Viewers get the deterministic, read-only lifecycle trace (no persistence, no AI explanation)
        if (!body.click_id) throw new Error("Viewers can trace individual click IDs; scope investigations require the analyst role.");
        setInv(await api.attributionReadOnly(body.click_id));
      } else {
        setInv(await api.investigate(body));
      }
    } catch (e) {
      setErr(e as Error);
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (clickId.trim()) void investigate({ click_id: clickId.trim().toUpperCase() });
    else if (txn.trim()) void investigate({ transaction_id: txn.trim() });
    else if (filters.campaign_id || filters.publisher_id) void investigate({ campaign_id: filters.campaign_id || undefined, publisher_id: filters.publisher_id || undefined });
  }

  const setF = (k: keyof typeof filters, v: string) => { setPage(1); setFilters((f) => ({ ...f, [k]: v })); };

  return (
    <div>
      <PageHeader title="Attribution Detective" description="Trace a click through every step of the attribution lifecycle and pinpoint where it broke." />
      <Card>
        <form onSubmit={submit} className="grid gap-3 md:grid-cols-2 xl:grid-cols-[1fr_1fr_1fr_1fr_auto]" data-testid="attribution-form">
          <Input label="Click ID" placeholder="e.g. CLK102" value={clickId} onChange={(e) => setClickId(e.target.value)} data-testid="click-id-input" />
          <Input label="Transaction ID" placeholder="e.g. TXN-ADV002-DUP-7781" value={txn} onChange={(e) => setTxn(e.target.value)} data-testid="txn-input" />
          <Select label="Campaign" value={filters.campaign_id} onChange={(e) => setF("campaign_id", e.target.value)} data-testid="campaign-filter"
            options={[{ value: "", label: "All campaigns" }, ...(campaigns.data?.items || []).map((c) => ({ value: c.campaign_id, label: `${c.campaign_id} · ${c.name}` }))]} />
          <Select label="Publisher" value={filters.publisher_id} onChange={(e) => setF("publisher_id", e.target.value)} data-testid="publisher-filter"
            options={[{ value: "", label: "All publishers" }, ...(pubs.data || []).map((p) => ({ value: p.publisher_id, label: `${p.publisher_id} · ${p.name}` }))]} />
          <div className="flex items-end">
            <Button type="submit" loading={busy} disabled={!clickId && !txn && !filters.campaign_id && !filters.publisher_id} className="w-full" data-testid="investigate-button">
              <Search className="h-4 w-4" />Investigate
            </Button>
          </div>
        </form>
        <p className="mt-2 text-xs text-slate-500">Enter a click or transaction ID for a lifecycle trace, or pick a campaign / publisher to investigate missing conversions in that scope.</p>
        {!can("analyst") && <p className="mt-1 text-xs text-amber-700" data-testid="viewer-notice">Viewer role: you can trace click IDs (read-only, deterministic). Saved AI investigations require the analyst role.</p>}
      </Card>

      <div className="mt-4 grid grid-cols-[minmax(0,1fr)] gap-4 2xl:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
        <Card className="min-w-0" title="Click explorer" subtitle="Filter clicks and click a row to investigate it"
          action={<div className="flex flex-wrap justify-end gap-2">
            <Input type="date" value={filters.start} onChange={(e) => setF("start", e.target.value)} aria-label="Start date" data-testid="date-start" className="py-1 text-xs" />
            <Input type="date" value={filters.end} onChange={(e) => setF("end", e.target.value)} aria-label="End date" data-testid="date-end" className="py-1 text-xs" />
            <Select value={filters.outcome} onChange={(e) => setF("outcome", e.target.value)} aria-label="Outcome" className="py-1 text-xs"
              options={[{ value: "", label: "All outcomes" }, { value: "converted", label: "Converted" }, { value: "rejected_postback", label: "Rejected postback" }, { value: "no_conversion", label: "No conversion" }]} />
          </div>}>
          {clicks.error ? <ErrorState error={clicks.error} onRetry={clicks.reload} /> : clicks.loading && !clicks.data ? <Spinner /> : (
            <>
              <DataTable testId="click-table" rows={clicks.data?.items || []} empty="No clicks match these filters"
                onRowClick={(r) => { setClickId(r.click_id); void investigate({ click_id: r.click_id }); }}
                columns={[
                  { key: "click_id", label: "Click", render: (r) => <span className="font-mono text-xs">{r.click_id}</span> },
                  { key: "campaign_id", label: "Campaign" },
                  { key: "publisher_id", label: "Publisher" },
                  { key: "clicked_at", label: "Clicked", render: (r) => <span className="whitespace-nowrap text-xs">{fmtDate(r.clicked_at)}</span> },
                  { key: "outcome", label: "Outcome", render: (r) => <OutcomePill outcome={r.outcome} status={r.conversion_status} /> },
                ]} />
              <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
                <span>{clicks.data?.total.toLocaleString()} clicks</span>
                <div className="flex gap-1">
                  <Button variant="secondary" className="px-2 py-1 text-xs" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</Button>
                  <Button variant="secondary" className="px-2 py-1 text-xs" disabled={!clicks.data || page * 10 >= clicks.data.total} onClick={() => setPage(page + 1)}>Next</Button>
                </div>
              </div>
            </>
          )}
        </Card>
        <div className="min-w-0">
          {err && <ErrorState error={err} />}
          {busy && <Spinner label="Correlating click, postbacks and conversions…" />}
          {!busy && inv && <InvestigationView inv={inv} />}
          {!busy && !inv && !err && (
            <Card><div className="py-10 text-center text-sm text-slate-500" data-testid="quick-picks">
              {suggestions.data?.example_clicks.length ? (<>Try{" "}
                {suggestions.data.example_clicks.map((c, i) => (
                  <span key={c.click_id}>{i > 0 && ", "}<button className="font-mono text-brand-700 underline" onClick={() => { setClickId(c.click_id); void investigate({ click_id: c.click_id }); }}>{c.click_id}</button> ({c.label})</span>
                ))}, or click a row in the explorer.</>) : "Enter a click ID or click a row in the explorer to start."}
            </div></Card>
          )}
        </div>
      </div>
    </div>
  );
}

function OutcomePill({ outcome, status }: { outcome: string; status?: string | null }) {
  const [label, cls] = outcome === "converted"
    ? [`converted · ${status}`, status === "approved" ? "bg-emerald-100 text-emerald-800" : status === "pending" ? "bg-sky-100 text-sky-800" : "bg-slate-200 text-slate-700"]
    : outcome === "rejected_postback" ? ["postback rejected", "bg-rose-100 text-rose-800"] : ["no conversion", "bg-slate-100 text-slate-500"];
  return <span className={`inline-flex whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ${cls}`}>{label}</span>;
}
