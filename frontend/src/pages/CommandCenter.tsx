import { Bot, Plus, Send, Sparkles, User as UserIcon } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { InvestigationView } from "../components/InvestigationView";
import { AISourceBadge, Button, Card, ErrorState, Input, PageHeader, SeverityBadge } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { Investigation } from "../types";

const FALLBACK_SUGGESTIONS = [
  "Investigate missing conversions for campaign CMP001",
  "Find failed publisher postbacks",
  "Show campaigns with declining conversion rates",
  "Find duplicate transaction IDs",
  "Investigate click ID CLK102",
  "Compare advertiser and platform conversions",
  "Why is publisher PUB001 not receiving postbacks?",
  "Find suspicious traffic spikes",
];

interface Turn { question: string; inv?: Investigation; error?: Error; intent?: any }

export default function CommandCenter() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [message, setMessage] = useState("");
  const [campaign, setCampaign] = useState("");
  const [publisher, setPublisher] = useState("");
  const [click, setClick] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [conversation, setConversation] = useState<string | undefined>(params.get("conversation") || undefined);
  const [selected, setSelected] = useState<number | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const tenantSuggestions = useAsync(() => api.suggestions(), []);
  const SUGGESTIONS = tenantSuggestions.data?.questions.length ? tenantSuggestions.data.questions : FALLBACK_SUGGESTIONS;

  const loadedConv = useRef<string | undefined>(conversation);
  const autoAsked = useRef(false);
  useEffect(() => {
    const conv = params.get("conversation");
    // only load history when opening a conversation from elsewhere (History page / refresh), not after our own ask()
    if (!conv || (loadedConv.current === conv && turns.length)) return;
    loadedConv.current = conv;
    api.investigations({ conversation_id: conv, page_size: 100 }).then((p) => {
      const t = p.items.map((i: any) => ({ question: i.query, inv: i.result as Investigation }));
      setTurns(t);
      setSelected(t.length - 1);
    }).catch(() => undefined);
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps

  // Deep link for demos: /command-center?q=... asks the question once on open
  useEffect(() => {
    const q = params.get("q");
    if (q && !autoAsked.current && can("analyst")) {
      autoAsked.current = true;
      setParams({}, { replace: true });
      void ask(q);
    }
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns.length]);

  async function ask(q: string) {
    if (!q.trim() || busy) return;
    setBusy(true);
    const idx = turns.length;
    setTurns((t) => [...t, { question: q }]);
    setSelected(idx);
    setMessage("");
    try {
      const res = await api.chat({ message: q, campaign_id: campaign || undefined, publisher_id: publisher || undefined, click_id: click || undefined, conversation_id: conversation });
      setConversation(res.conversation_id);
      loadedConv.current = res.conversation_id;
      if (params.get("conversation") !== res.conversation_id) setParams({ conversation: res.conversation_id }, { replace: true });
      setTurns((t) => t.map((x, i) => (i === idx ? { ...x, inv: res.investigation, intent: res.intent } : x)));
    } catch (e) {
      setTurns((t) => t.map((x, i) => (i === idx ? { ...x, error: e as Error } : x)));
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void ask(message);
  }

  function newConversation() {
    setTurns([]);
    setConversation(undefined);
    setSelected(null);
    setParams({});
  }

  const current = selected !== null ? turns[selected] : undefined;

  return (
    <div>
      <PageHeader title="AI Command Center" description="Ask in natural language. Sentinel routes your question to a deterministic investigation workflow, then explains the evidence."
        actions={<Button variant="secondary" onClick={newConversation}><Plus className="h-4 w-4" />New conversation</Button>} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[400px_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-4">
          <Card title="Conversation" subtitle={conversation ? `ID ${conversation.slice(0, 8)}` : "New"}>
            <div className="max-h-[420px] space-y-3 overflow-y-auto pr-1" data-testid="chat-thread">
              {!turns.length && (
                <div className="space-y-2">
                  <p className="flex items-center gap-1.5 text-xs font-medium text-slate-500"><Sparkles className="h-3.5 w-3.5" />Suggested questions</p>
                  <div className="flex flex-wrap gap-1.5" data-testid="suggestions">
                    {SUGGESTIONS.map((s) => (
                      <button key={s} onClick={() => ask(s)} disabled={!can("analyst")}
                        className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-700 hover:border-brand-500 hover:text-brand-700 disabled:opacity-50">{s}</button>
                    ))}
                  </div>
                </div>
              )}
              {turns.map((t, i) => (
                <div key={i} className="space-y-1.5">
                  <div className="flex gap-2"><UserIcon className="mt-0.5 h-4 w-4 flex-none text-slate-400" /><p className="text-sm text-slate-800">{t.question}</p></div>
                  <button onClick={() => setSelected(i)} data-testid="chat-answer"
                    className={`ml-6 block w-[calc(100%-1.5rem)] rounded-lg border p-2.5 text-left ${selected === i ? "border-brand-500 bg-brand-50/50" : "border-slate-200 hover:border-slate-300"}`}>
                    {t.inv ? (
                      <>
                        <div className="flex flex-wrap items-center gap-2"><Bot className="h-4 w-4 text-brand-600" /><SeverityBadge severity={t.inv.severity} /><span className="text-xs font-medium text-slate-700">{t.inv.issue_category}</span></div>
                        <p className="mt-1 line-clamp-3 text-xs text-slate-600">{t.inv.summary}</p>
                      </>
                    ) : t.error ? <p className="text-xs text-rose-600">{t.error.message}</p> : <p className="animate-pulse text-xs text-slate-500">Investigating…</p>}
                  </button>
                </div>
              ))}
              <div ref={bottom} />
            </div>
          </Card>
          <Card>
            {!can("analyst") && <p className="mb-2 text-xs text-amber-700">Viewer role: running investigations requires the analyst role.</p>}
            <form onSubmit={submit} className="space-y-3" data-testid="chat-form">
              <textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={3} maxLength={2000} placeholder="e.g. Why are conversions missing for campaign CMP001?"
                data-testid="chat-input"
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(message); } }}
                className="w-full resize-none rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100" />
              <div className="grid grid-cols-3 gap-2">
                <Input placeholder="Campaign ID" value={campaign} onChange={(e) => setCampaign(e.target.value.toUpperCase())} data-testid="chat-campaign" />
                <Input placeholder="Publisher ID" value={publisher} onChange={(e) => setPublisher(e.target.value.toUpperCase())} data-testid="chat-publisher" />
                <Input placeholder="Click ID" value={click} onChange={(e) => setClick(e.target.value.toUpperCase())} data-testid="chat-click" />
              </div>
              <Button type="submit" className="w-full" loading={busy} disabled={!message.trim() || !can("analyst")} data-testid="chat-send"><Send className="h-4 w-4" />Investigate</Button>
            </form>
          </Card>
        </div>
        <div className="min-w-0" data-testid="chat-result-panel">
          {current?.inv ? (
            <>
              {current.intent && (
                <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  Routed to <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-700">{current.intent.intent}</span> →
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-700">{current.intent.workflow}</span>
                  <span>({current.intent.source === "claude" ? "Claude intent classifier" : "rule-based classifier"}, {current.intent.confidence} confidence: {current.intent.rationale})</span>
                  <AISourceBadge ai={current.inv.ai} />
                </div>
              )}
              {current.intent?.clarification && <p className="mb-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-800" data-testid="clarification">{current.intent.clarification}</p>}
              {current.intent?.alternatives?.length > 0 && (
                <div className="mb-3 flex flex-wrap items-center gap-1.5 text-xs text-slate-500" data-testid="intent-alternatives">
                  Also possible:
                  {current.intent.alternatives.map((w: string) => (
                    <button key={w} onClick={() => ask(`${current.question} (focus: ${w.replace(/_/g, " ")})`)} className="rounded-full border border-slate-200 px-2 py-0.5 hover:border-brand-500">{w.replace(/_/g, " ")}</button>
                  ))}
                </div>
              )}
              <InvestigationView inv={current.inv} />
            </>
          ) : current?.error ? <ErrorState error={current.error} onRetry={() => ask(current.question)} /> : (
            <Card><div className="flex flex-col items-center py-16 text-center"><Bot className="h-10 w-10 text-brand-500" />
              <p className="mt-3 text-sm font-medium text-slate-700">{busy ? "Running investigation…" : "Ask a question or pick a suggestion to start an investigation."}</p>
              <p className="mt-1 max-w-md text-xs text-slate-500">Data access is limited to predefined, tenant-scoped functions — the AI never writes SQL or changes configuration.</p></div></Card>
          )}
        </div>
      </div>
    </div>
  );
}
