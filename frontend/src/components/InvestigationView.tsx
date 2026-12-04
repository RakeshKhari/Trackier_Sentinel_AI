import clsx from "clsx";
import { CheckCircle2, ChevronDown, ChevronRight, CircleDashed, CircleHelp, GitMerge, Lightbulb, ListChecks, ShieldCheck, XCircle, AlertCircle } from "lucide-react";
import { useState } from "react";
import type { Investigation, LifecycleCheck } from "../types";
import { AISourceBadge, Card, ConfidenceBadge, DataTable, SeverityBadge, fmtDate } from "./ui";

const CHECK_ICON = {
  pass: <CheckCircle2 className="h-5 w-5 text-emerald-500" />,
  fail: <XCircle className="h-5 w-5 text-rose-500" />,
  warn: <AlertCircle className="h-5 w-5 text-amber-500" />,
  skip: <CircleDashed className="h-5 w-5 text-slate-300" />,
  unknown: <CircleHelp className="h-5 w-5 text-slate-400" />,
};

export function LifecycleTimeline({ checks }: { checks: LifecycleCheck[] }) {
  return (
    <ol className="relative space-y-0" data-testid="lifecycle-timeline">
      {checks.map((c, i) => (
        <li key={c.key} className="relative flex gap-3 pb-4" data-testid={`check-${c.key}`} data-status={c.status}>
          {i < checks.length - 1 && <span className="absolute left-[9px] top-6 h-full w-px bg-slate-200" />}
          <span className="relative z-10 bg-white">{CHECK_ICON[c.status]}</span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className={clsx("text-sm font-medium", c.status === "fail" ? "text-rose-700" : c.status === "warn" ? "text-amber-700" : "text-slate-800")}>
                {c.step}. {c.title}
              </p>
              {c.timestamp && <span className="text-xs text-slate-400">{fmtDate(c.timestamp)}</span>}
            </div>
            <p className="mt-0.5 text-xs text-slate-600">{c.detail}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}

function stepRange(checks: LifecycleCheck[], keys: string[]): string {
  const steps = checks.filter((c) => keys.includes(c.key)).map((c) => c.step).sort((a, b) => a - b);
  if (!steps.length) return "";
  return steps.length === 1 ? String(steps[0]) : `${steps[0]}–${steps[steps.length - 1]}`;
}

export function LifecycleFlow({ checks }: { checks: LifecycleCheck[] }) {
  const groups = [
    { label: "Click", keys: ["click_exists"] },
    { label: "Campaign", keys: ["campaign_mapping"] },
    { label: "Publisher", keys: ["publisher_mapping"] },
    { label: "Adv. postback", keys: ["advertiser_postback"] },
    { label: "Click ID match", keys: ["postback_click_id", "click_id_match"] },
    { label: "Conversion", keys: ["transaction_unique", "conversion_status"] },
    { label: "Pub. postback", keys: ["publisher_postback_triggered", "publisher_postback_success"] },
    { label: "Reporting", keys: ["reporting"] },
  ];
  const rank = { fail: 4, warn: 3, unknown: 2, skip: 1, pass: 0 } as const;
  return (
    <div className="flex flex-wrap items-center gap-1.5" data-testid="lifecycle-flow">
      {groups.map((g, i) => {
        const sts = checks.filter((c) => g.keys.includes(c.key)).map((c) => c.status);
        const worst = sts.sort((a, b) => rank[b] - rank[a])[0] || "unknown";
        return (
          <div key={g.label} className="flex items-center gap-1.5">
            <span className={clsx("rounded-lg px-2.5 py-1.5 text-xs font-medium ring-1 ring-inset",
              worst === "pass" && "bg-emerald-50 text-emerald-700 ring-emerald-200",
              worst === "fail" && "bg-rose-50 text-rose-700 ring-rose-200",
              worst === "warn" && "bg-amber-50 text-amber-700 ring-amber-200",
              (worst === "skip" || worst === "unknown") && "bg-slate-50 text-slate-400 ring-slate-200")}>
              <span className="mr-1 opacity-60">{stepRange(checks, g.keys)}</span>{g.label}
            </span>
            {i < groups.length - 1 && <ChevronRight className="h-3.5 w-3.5 text-slate-300" />}
          </div>
        );
      })}
    </div>
  );
}

const STEP_MEANING: Record<string, string> = {
  click_exists: "The platform has no record of this click, so nothing downstream can be attributed to it.",
  campaign_mapping: "The advertiser reported the conversion against a different campaign than the click.",
  publisher_mapping: "The publisher that sent the click is not assigned to the campaign.",
  advertiser_postback: "The advertiser's conversion notification is missing, rejected or late.",
  postback_click_id: "The advertiser's postback did not carry the click ID where the platform expects it, so the conversion could not be matched.",
  click_id_match: "The click ID in the postback does not match a recorded click.",
  transaction_unique: "The same transaction was counted more than once.",
  conversion_status: "The conversion was not attributed, or its status/timing is invalid.",
  publisher_postback_triggered: "The publisher was never notified about its conversion.",
  publisher_postback_success: "The publisher's endpoint did not accept the notification, so the publisher's own reporting is missing this conversion.",
  reporting: "Reporting does not reflect this conversion.",
};

/** Plain-language summary of where the lifecycle broke and which later steps are only consequences. */
export function BreakPoint({ checks }: { checks: LifecycleCheck[] }) {
  if (!checks.length) return null;
  const first = checks.find((c) => c.status === "fail") || checks.find((c) => c.status === "warn");
  if (!first) {
    return (
      <div className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800" data-testid="break-point">
        <CheckCircle2 className="h-4 w-4" />All {checks.length} lifecycle steps passed: the click was tracked, attributed, notified and reported.
      </div>
    );
  }
  const later = checks.filter((c) => c.step > first.step && (c.status === "fail" || c.status === "skip" || c.status === "warn"));
  const broke = first.status === "fail";
  return (
    <div className={clsx("rounded-lg px-3 py-2.5 text-sm", broke ? "bg-rose-50 text-rose-900" : "bg-amber-50 text-amber-900")} data-testid="break-point">
      <p className="font-semibold">
        {broke ? "Broke" : "Needs attention"} at step {first.step} of {checks.length}: {first.title}
      </p>
      <p className="mt-0.5 text-xs">{STEP_MEANING[first.key] || first.detail}</p>
      {later.length > 0 && (
        <p className="mt-1 text-xs opacity-80">
          Steps {later.map((c) => c.step).join(", ")} are downstream of this point and fail or are skipped as a consequence; fix step {first.step} first.
        </p>
      )}
    </div>
  );
}

function EntityChips({ inv }: { inv: Investigation }) {
  const e = inv.entities || {};
  const chips = [
    ["Campaign", e.campaign_id && `${e.campaign_id}${e.campaign_name ? ` · ${e.campaign_name}` : ""}`],
    ["Advertiser", e.advertiser_id && `${e.advertiser_id}${e.advertiser_name ? ` · ${e.advertiser_name}` : ""}`],
    ["Publisher", e.publisher_id && `${e.publisher_id}${e.publisher_name ? ` · ${e.publisher_name}` : ""}`],
    ["Click ID", e.click_id],
    ["Transaction", e.transaction_id],
  ].filter(([, v]) => v) as [string, string][];
  if (!chips.length) return null;
  return (
    <div className="flex flex-wrap gap-2" data-testid="entity-chips">
      {chips.map(([k, v]) => (
        <span key={k} className="rounded-md bg-slate-100 px-2 py-1 text-xs text-slate-700">
          <span className="text-slate-500">{k}:</span> <span className="font-mono">{v}</span>
        </span>
      ))}
    </div>
  );
}

function EvidenceCard({ ev }: { ev: Investigation["evidence"][number] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/50" data-testid="evidence-card">
      <button className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left" onClick={() => setOpen(!open)}>
        <div className="min-w-0">
          <p className="truncate text-xs font-medium text-slate-800">{ev.label}</p>
          <p className="text-[11px] text-slate-500">
            <span className="font-mono">{ev.source}</span> · <span className="font-mono">{ev.reference}</span>
            {ev.observed_at && <> · {fmtDate(ev.observed_at)}</>}
          </p>
        </div>
        <span className="flex items-center gap-2">
          <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-emerald-700">{ev.kind}</span>
          {open ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}
        </span>
      </button>
      {open && (
        <dl className="grid grid-cols-1 gap-x-4 gap-y-1 border-t border-slate-200 px-3 py-2 text-xs sm:grid-cols-2">
          {Object.entries(ev.data).map(([k, v]) => (
            <div key={k} className="flex min-w-0 gap-2">
              <dt className="flex-none text-slate-500">{k}</dt>
              <dd className="min-w-0 break-all font-mono text-slate-800">{v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

export function InvestigationView({ inv, compact = false }: { inv: Investigation; compact?: boolean }) {
  const rc = inv.root_cause ?? null;
  const tables = Object.entries(inv.tables || {}).filter(([, rows]) => rows && rows.length);
  return (
    <div className="space-y-4" data-testid="investigation-result">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{inv.intent.replace(/_/g, " ")} · {inv.workflow.replace(/_/g, " ")}</p>
            <h2 className="mt-1 text-lg font-semibold text-slate-900" data-testid="investigation-title">{inv.title}</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <SeverityBadge severity={inv.severity} testId="investigation-severity" />
            <ConfidenceBadge confidence={inv.confidence} />
            <AISourceBadge ai={inv.ai} />
          </div>
        </div>
        {inv.issue_category && (
          <p className="mt-3 text-sm">
            <span className="text-slate-500">Issue category: </span>
            <span className="font-semibold text-slate-900" data-testid="issue-category">{inv.issue_category}</span>
          </p>
        )}
        <p className="mt-2 text-sm leading-relaxed text-slate-700" data-testid="investigation-summary">{inv.summary}</p>
        <div className="mt-3"><EntityChips inv={inv} /></div>
        {inv.checks?.length > 0 && <div className="mt-4 space-y-3"><LifecycleFlow checks={inv.checks} /><BreakPoint checks={inv.checks} /></div>}
      </Card>

      {rc && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title={<span className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-emerald-600" />Confirmed facts</span>}
            subtitle="Computed deterministically from tracking records">
            <ul className="space-y-2 text-sm text-slate-700" data-testid="confirmed-facts">
              {rc.confirmed_facts.map((f, i) => <li key={i} className="flex gap-2"><span className="mt-1.5 h-1.5 w-1.5 flex-none rounded-full bg-emerald-500" />{f}</li>)}
            </ul>
          </Card>
          <Card title={<span className="flex items-center gap-2"><Lightbulb className="h-4 w-4 text-violet-600" />Root cause analysis (hypotheses)</span>}
            subtitle={inv.ai?.note}>
            <p className="text-sm text-slate-700" data-testid="root-cause-summary">{rc.summary}</p>
            {rc.confidence_rationale && (
              <p className="mt-2 rounded-md bg-slate-50 p-2 text-xs text-slate-600" data-testid="confidence-rationale">
                <span className="font-semibold">Why this confidence: </span>{rc.confidence_rationale}
              </p>
            )}
            {rc.probable_causes.length > 0 && (
              <ol className="mt-3 space-y-2" data-testid="hypotheses">
                {rc.probable_causes.map((c, i) => (
                  <li key={i} className="rounded-lg bg-violet-50/60 p-2.5 text-sm text-slate-800" data-testid="hypothesis">
                    <div className="flex items-start justify-between gap-2">
                      <span><span className="mr-1 text-xs font-semibold text-violet-700">H{i + 1}</span>{c.cause}</span>
                      <span className="flex flex-none flex-col items-end">
                        <ConfidenceBadge confidence={c.confidence} />
                        {c.confidence_capped && <span className="mt-0.5 text-[10px] text-amber-700" title="Lowered to the deterministic evidence-strength ceiling">capped by evidence</span>}
                      </span>
                    </div>
                    {c.rationale && <p className="mt-1 text-xs text-slate-600">{c.rationale}</p>}
                    <div className="mt-1 flex flex-wrap gap-1">
                      {c.supporting_evidence.map((e) => <span key={`s${e}`} className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] text-emerald-800" title="supports">+ {e}</span>)}
                      {(c.contradicting_evidence || []).map((e) => <span key={`c${e}`} className="rounded bg-rose-100 px-1.5 py-0.5 font-mono text-[10px] text-rose-800" title="contradicts">− {e}</span>)}
                    </div>
                    {c.how_to_confirm && <p className="mt-1 text-[11px] text-slate-500"><span className="font-medium">To confirm:</span> {c.how_to_confirm}</p>}
                  </li>
                ))}
              </ol>
            )}
            {!compact && (rc.assumptions?.length ?? 0) > 0 && (
              <div className="mt-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Assumptions (not proven)</p>
                <ul className="mt-1 list-disc pl-5 text-sm text-slate-600" data-testid="assumptions">{rc.assumptions!.map((a, i) => <li key={i}>{a}</li>)}</ul>
              </div>
            )}
            {!compact && rc.alternative_explanations.length > 0 && (
              <div className="mt-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Alternative explanations</p>
                <ul className="mt-1 list-disc pl-5 text-sm text-slate-600">{rc.alternative_explanations.map((a, i) => <li key={i}>{a}</li>)}</ul>
              </div>
            )}
            {!compact && rc.missing_evidence.length > 0 && (
              <div className="mt-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Missing evidence</p>
                <ul className="mt-1 list-disc pl-5 text-sm text-slate-600">{rc.missing_evidence.map((a, i) => <li key={i}>{a}</li>)}</ul>
              </div>
            )}
          </Card>
        </div>
      )}

      {(rc?.next_steps?.length ?? 0) > 0 ? (
        <Card title={<span className="flex items-center gap-2"><ListChecks className="h-4 w-4 text-brand-600" />Next investigation steps</span>}
          subtitle="Ordered by priority; each step says which hypothesis it confirms or rules out">
          <ol className="space-y-2 text-sm text-slate-700" data-testid="recommended-actions">
            {rc!.next_steps!.map((n, i) => (
              <li key={i} className="flex gap-2">
                <span className="flex h-5 w-5 flex-none items-center justify-center rounded-full bg-brand-50 text-xs font-semibold text-brand-700">{i + 1}</span>
                <div>
                  <p>{n.action} <span className={clsx("ml-1 rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase", n.priority === "high" ? "bg-rose-50 text-rose-700" : n.priority === "medium" ? "bg-amber-50 text-amber-700" : "bg-slate-100 text-slate-600")}>{n.priority}</span></p>
                  {n.purpose && <p className="text-xs text-slate-500">{n.purpose}</p>}
                </div>
              </li>
            ))}
          </ol>
          {inv.recommended_actions?.length > 0 && (
            <details className="mt-3 text-sm text-slate-600">
              <summary className="cursor-pointer text-xs font-medium text-slate-500">Playbook actions ({inv.recommended_actions.length})</summary>
              <ul className="mt-1 list-disc pl-5">{inv.recommended_actions.map((a, i) => <li key={i}>{a}</li>)}</ul>
            </details>
          )}
        </Card>
      ) : inv.recommended_actions?.length > 0 && (
        <Card title={<span className="flex items-center gap-2"><ListChecks className="h-4 w-4 text-brand-600" />Recommended next actions</span>}>
          <ol className="space-y-1.5 text-sm text-slate-700" data-testid="recommended-actions">
            {inv.recommended_actions.map((a, i) => (
              <li key={i} className="flex gap-2"><span className="flex h-5 w-5 flex-none items-center justify-center rounded-full bg-brand-50 text-xs font-semibold text-brand-700">{i + 1}</span>{a}</li>
            ))}
          </ol>
        </Card>
      )}

      {(inv.correlations?.length ?? 0) > 0 && (
        <Card title={<span className="flex items-center gap-2"><GitMerge className="h-4 w-4 text-brand-600" />Cross-record correlations</span>}
          subtitle="Computed deterministically before any explanation is generated" testId="correlations">
          <ul className="space-y-2">
            {inv.correlations!.map((c) => (
              <li key={c.id} className="rounded-lg border border-slate-200 p-2.5" data-testid="correlation">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={clsx("rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase",
                    c.strength === "strong" ? "bg-emerald-100 text-emerald-800" : c.strength === "moderate" ? "bg-sky-100 text-sky-800" : "bg-slate-100 text-slate-600")}>{c.strength}</span>
                  <span className="text-sm font-medium text-slate-800">{c.title}</span>
                  <span className="font-mono text-[10px] text-slate-400">{c.id}</span>
                  {rc?.correlations_used?.includes(c.id) && <span className="text-[10px] text-violet-700">used in explanation</span>}
                </div>
                <p className="mt-1 text-xs text-slate-600">{c.statement}</p>
                {(c.supports.length > 0 || c.contradicts.length > 0) && (
                  <p className="mt-1 text-[11px] text-slate-500">
                    {c.supports.length > 0 && <>supports <span className="font-mono">{c.supports.join(", ")}</span></>}
                    {c.contradicts.length > 0 && <> · contradicts <span className="font-mono">{c.contradicts.join(", ")}</span></>}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {!compact && inv.checks?.length > 0 && (
        <Card title="Attribution lifecycle checks" subtitle="Click → campaign → publisher → advertiser postback → click ID → conversion → publisher postback → reporting">
          <LifecycleTimeline checks={inv.checks} />
        </Card>
      )}

      {inv.issues?.length > 0 && (
        <Card title={`Findings (${inv.issues.length})`}>
          <ul className="divide-y divide-slate-100" data-testid="issues-list">
            {inv.issues.map((i, idx) => (
              <li key={idx} className="flex items-start gap-3 py-2.5">
                <SeverityBadge severity={i.severity} />
                <div className="min-w-0">
                  <p className="text-sm font-medium text-slate-800">{i.title}</p>
                  <p className="text-xs text-slate-600">{i.description}</p>
                  <p className="mt-0.5 text-[11px] text-slate-400">{i.category} · <span className="font-mono">{i.code}</span> · {i.kind}</p>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {!compact && inv.evidence?.length > 0 && (
        <Card title={`Evidence (${inv.evidence.length})`} subtitle="Source records with references. Secrets are masked.">
          <div className="grid gap-2 md:grid-cols-2">{inv.evidence.slice(0, 30).map((e, i) => <EvidenceCard key={i} ev={e} />)}</div>
        </Card>
      )}

      {!compact && tables.map(([name, rows]) => (
        <Card key={name} title={name.replace(/_/g, " ")}>
          <DataTable rows={rows.slice(0, 50)} columns={Object.keys(rows[0]).slice(0, 9).map((k) => ({ key: k, label: k.replace(/_/g, " ") }))} />
        </Card>
      ))}

      {!compact && Object.values(inv.timestamps || {}).some(Boolean) && (
        <Card title="Relevant timestamps (UTC)">
          <dl className="grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
            {Object.entries(inv.timestamps).filter(([, v]) => v).map(([k, v]) => (
              <div key={k}><dt className="text-xs text-slate-500">{k.replace(/_/g, " ")}</dt><dd className="font-mono text-slate-800">{fmtDate(v)}</dd></div>
            ))}
          </dl>
        </Card>
      )}
    </div>
  );
}
