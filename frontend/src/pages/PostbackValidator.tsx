import { CheckCircle2, Copy, Info, Plus, Save, ShieldAlert, Trash2, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { InvestigationView } from "../components/InvestigationView";
import { Button, Card, DataTable, ErrorState, PageHeader, Select, Spinner } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { Investigation, MacroField, PostbackProfile, PostbackValidation } from "../types";

const EXAMPLES = [
  { key: "mapping", label: "Incorrect macro mapping", url: "https://network.example/conversion?click_id={p1}&amount={amount}" },
  { key: "valid", label: "Valid example", url: "https://network.example/conversion?click_id={click_id}&txn_id={txn_id}&amount={amount}&status={status}&security_token=a1b2c3d4e5f6g7h8" },
  { key: "malformed", label: "Malformed", url: "http://network.example/conv?click_id={click_id&amount=10.00&amount=12 50&x=%zz" },
];

const LEVEL_ICON = { error: <XCircle className="h-4 w-4 text-rose-500" />, warning: <ShieldAlert className="h-4 w-4 text-amber-500" />, info: <Info className="h-4 w-4 text-slate-400" /> };

export default function PostbackValidator() {
  const { can } = useAuth();
  const profiles = useAsync(() => api.profiles(), []);
  const advertisers = useAsync(() => api.advertisers(), []);
  const [profileId, setProfileId] = useState<number | undefined>(undefined);
  const [advertiserId, setAdvertiserId] = useState("");
  // default to THIS tenant's first advertiser profile (never a hardcoded id from another tenant)
  useEffect(() => {
    if (profileId === undefined && profiles.data?.length) {
      setProfileId((profiles.data.find((p) => p.integration_type === "advertiser") || profiles.data[0]).id);
    }
  }, [profiles.data, profileId]);
  const [url, setUrl] = useState(EXAMPLES[0].url);
  const [result, setResult] = useState<PostbackValidation | null>(null);
  const [inv, setInv] = useState<Investigation | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [copied, setCopied] = useState(false);

  const [params, setParams] = useSearchParams();
  const autoRun = useRef(false);
  useEffect(() => {
    const ex = params.get("example");
    if (!ex || autoRun.current || !profiles.data || !advertisers.data) return;
    autoRun.current = true;
    const preset = EXAMPLES.find((e) => e.key === ex) || EXAMPLES[0];
    const adv = params.get("adv") || "";
    const advProfile = advertisers.data.find((a) => a.advertiser_id === adv)?.postback_profile_id;
    const prof = advProfile || profileId || profiles.data[0]?.id;
    setUrl(preset.url);
    setAdvertiserId(adv);
    setProfileId(prof);
    setParams({}, { replace: true });
    void validate(preset.url, prof, adv);
  }, [params, profiles.data, advertisers.data]); // eslint-disable-line react-hooks/exhaustive-deps

  async function validate(u = url, prof = profileId, adv = advertiserId) {
    setBusy(true);
    setErr(null);
    try {
      setResult(null);
      setInv(null);
      const r = await api.validatePostback(u, prof, true, adv || undefined);
      setResult(r.validation);
      setInv(r.investigation);
    } catch (e) {
      setErr(e as Error);
    } finally {
      setBusy(false);
    }
  }

  const profile = profiles.data?.find((p) => p.id === profileId);

  return (
    <div>
      <PageHeader title="Postback Validator" description="Static analysis of advertiser/publisher postback templates against a configurable macro registry. No request is ever sent to the endpoint; secrets are masked." />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Card title="Validate a postback URL">
          <div className="space-y-3">
            <label className="block text-xs font-medium text-slate-600">
              <span className="mb-1 block">Postback URL</span>
              <textarea value={url} onChange={(e) => setUrl(e.target.value)} rows={3} maxLength={4096} data-testid="postback-url"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100" />
            </label>
            <div className="flex flex-wrap gap-1.5">
              {EXAMPLES.map((e) => <button key={e.label} onClick={() => setUrl(e.url)} className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-200">{e.label}</button>)}
            </div>
            {profiles.error && <ErrorState error={profiles.error} onRetry={profiles.reload} />}
            <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto]">
              <Select label="Compare with live postbacks from" value={advertiserId} onChange={(e) => {
                setAdvertiserId(e.target.value);
                const a = advertisers.data?.find((x) => x.advertiser_id === e.target.value);
                if (a?.postback_profile_id) setProfileId(a.postback_profile_id);
              }} data-testid="advertiser-select"
                options={[{ value: "", label: "No advertiser (template only)" }, ...(advertisers.data || []).map((a) => ({ value: a.advertiser_id, label: `${a.advertiser_id} · ${a.name}` }))]} />
              <Select label="Integration profile" value={profileId ? String(profileId) : ""} onChange={(e) => setProfileId(e.target.value ? Number(e.target.value) : undefined)} data-testid="profile-select"
                options={[{ value: "", label: "No profile (generic heuristics)" }, ...(profiles.data || []).map((p) => ({ value: String(p.id), label: `${p.name}${p.is_example ? " (example)" : ""}` }))]} />
              <div className="flex items-end"><Button onClick={() => validate()} loading={busy} disabled={!url.trim() || !can("analyst")} data-testid="validate-button">Validate</Button></div>
            </div>
            {!can("analyst") && <p className="text-xs text-amber-700">Viewer role: validation requires the analyst role. You can browse the macro registry.</p>}
            <p className="text-[11px] text-slate-500">Selecting an advertiser diffs the template against the parameters that advertiser actually sent (per campaign), exposing live integration changes.</p>
          </div>
        </Card>
        <MacroRegistry profile={profile} canEdit={can("admin")} onSaved={() => profiles.reload()} />
      </div>

      {err && <div className="mt-4"><ErrorState error={err} /></div>}
      {result && (
        <div className="mt-4 grid gap-4 lg:grid-cols-3" data-testid="validation-result">
          <Card title="Validation summary" className="lg:col-span-1">
            <div className="flex items-center gap-3">
              {result.valid ? <CheckCircle2 className="h-10 w-10 text-emerald-500" /> : <XCircle className="h-10 w-10 text-rose-500" />}
              <div>
                <p className="text-lg font-semibold" data-testid="validation-status">{result.valid ? "Valid" : "Invalid"}</p>
                <p className="text-sm text-slate-500">Score {result.score}/100 · {result.profile_name || "no profile"}</p>
              </div>
            </div>
            <p className="mt-3 text-xs text-slate-600">{result.summary}</p>
            <p className="mt-3 break-all rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-600">{result.url_masked}</p>
            {result.missing_required.length > 0 && (
              <div className="mt-3" data-testid="missing-params">
                <p className="text-xs font-semibold uppercase text-slate-500">Missing required</p>
                <div className="mt-1 flex flex-wrap gap-1">{result.missing_required.map((m) => <span key={m} className="rounded bg-rose-100 px-2 py-0.5 font-mono text-xs text-rose-700">{m}</span>)}</div>
              </div>
            )}
            <p className="mt-3 text-[11px] text-slate-400">{result.note}</p>
          </Card>
          <Card title={`Findings (${result.findings.length})`} className="lg:col-span-2">
            <ul className="divide-y divide-slate-100" data-testid="validation-findings">
              {result.findings.map((f, i) => (
                <li key={i} className="flex gap-3 py-2" data-level={f.level}>
                  {LEVEL_ICON[f.level]}
                  <div className="min-w-0 text-sm">
                    <p className="text-slate-800">{f.message}</p>
                    <p className="text-[11px] text-slate-400"><span className="font-mono">{f.code}</span>{f.parameter && <> · param <span className="font-mono">{f.parameter}</span></>}</p>
                    {f.suggestion && <p className="mt-0.5 text-xs text-brand-700">Suggestion: {f.suggestion}</p>}
                  </div>
                </li>
              ))}
            </ul>
          </Card>
          <Card title="Extracted parameters" className="lg:col-span-2">
            <DataTable rows={result.parameters} columns={[
              { key: "name", label: "Parameter", render: (r) => <span className="font-mono">{r.name}</span> },
              { key: "value_masked", label: "Value", render: (r) => <span className="font-mono text-xs">{r.value_masked}</span> },
              { key: "is_macro", label: "Macro" },
              { key: "mapped_field", label: "Mapped field" },
              { key: "is_secret", label: "Secret (masked)" },
            ]} />
          </Card>
          {result.observed && (
            <Card title={`Observed live postbacks · ${result.observed.advertiser_id}`} className="lg:col-span-3" testId="observed-params"
              subtitle={result.observed.postbacks_analyzed ? `${result.observed.postbacks_analyzed} postbacks analysed; recent window from ${result.observed.window_start?.slice(0, 10)}` : result.observed.note}>
              <DataTable rows={result.observed.params} empty="No postbacks received from this advertiser yet" columns={[
                { key: "param", label: "Parameter", render: (r) => <span className="font-mono">{r.param}</span> },
                { key: "in_template", label: "In template" },
                { key: "earlier_share_pct", label: "Earlier share", render: (r) => r.earlier_share_pct === null ? "—" : `${r.earlier_share_pct}%` },
                { key: "recent_share_pct", label: "Recent share", render: (r) => r.recent_share_pct === null ? "—" : `${r.recent_share_pct}%` },
              ]} />
            </Card>
          )}
          <Card title="Suggested correction">
            {result.suggested_url ? (
              <>
                <p className="break-all rounded bg-emerald-50 p-2 font-mono text-[11px] text-emerald-800" data-testid="suggested-url">{result.suggested_url}</p>
                <Button variant="secondary" className="mt-2 text-xs" onClick={() => { void navigator.clipboard?.writeText(result.suggested_url || ""); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>
                  <Copy className="h-3.5 w-3.5" />{copied ? "Copied" : "Copy"}
                </Button>
                <p className="mt-2 text-[11px] text-slate-500">Replace &lt;SECURE_TOKEN&gt; with the advertiser's token via a secure channel.</p>
              </>
            ) : <p className="text-sm text-slate-500">Select an integration profile to generate a corrected template.</p>}
          </Card>
        </div>
      )}
      {inv && <div className="mt-4"><InvestigationView inv={inv} compact /></div>}
    </div>
  );
}

function MacroRegistry({ profile, canEdit, onSaved }: { profile?: PostbackProfile; canEdit: boolean; onSaved: () => void }) {
  const [draft, setDraft] = useState<PostbackProfile | null>(null);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  useEffect(() => { setDraft(profile ? JSON.parse(JSON.stringify(profile)) : null); setErr(null); }, [profile]);

  if (!draft) return <Card title="Macro registry"><p className="text-sm text-slate-500">No profile selected — generic heuristics (click ID, transaction ID, token presence) will be applied.</p></Card>;

  const setField = (k: string, patch: Partial<MacroField>) => setDraft({ ...draft, fields: { ...draft.fields, [k]: { ...draft.fields[k], ...patch } } });

  async function save(asNew: boolean) {
    if (!draft) return;
    setSaving(true);
    setErr(null);
    try {
      const { id, is_example, updated_at, ...body } = draft;
      void is_example; void updated_at;
      await api.saveProfile(asNew ? { ...body, name: `${body.name} (copy)` } : body, asNew ? undefined : id);
      onSaved();
    } catch (e) {
      setErr(e as Error);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card title="Macro registry" subtitle={`${draft.integration_type} profile · syntax ${draft.macro_open}macro${draft.macro_close}${draft.is_example ? " · example profile" : ""}`} testId="macro-registry">
      <p className="mb-3 text-xs text-slate-500">{draft.description}</p>
      <table className="w-full text-xs">
        <thead><tr className="text-left text-slate-500"><th className="pb-1">Field</th><th className="pb-1">Param</th><th className="pb-1">Macro</th><th className="pb-1">Req.</th>{canEdit && <th />}</tr></thead>
        <tbody>
          {Object.entries(draft.fields).map(([k, f]) => (
            <tr key={k} className="border-t border-slate-100">
              <td className="py-1.5 pr-2 font-medium text-slate-700">{k}</td>
              <td className="pr-2">{canEdit ? <input className="w-full rounded border border-slate-200 px-1.5 py-1 font-mono" value={f.param} onChange={(e) => setField(k, { param: e.target.value })} /> : <span className="font-mono">{f.param}</span>}</td>
              <td className="pr-2">{f.kind === "secret" ? <span className="text-slate-400">secret value</span> : canEdit ? <input className="w-full rounded border border-slate-200 px-1.5 py-1 font-mono" value={f.macro} onChange={(e) => setField(k, { macro: e.target.value })} /> : <span className="font-mono">{draft.macro_open}{f.macro}{draft.macro_close}</span>}</td>
              <td><input type="checkbox" checked={f.required} disabled={!canEdit} onChange={(e) => setField(k, { required: e.target.checked })} /></td>
              {canEdit && <td><button aria-label={`Remove ${k}`} onClick={() => { const { [k]: _, ...rest } = draft.fields; void _; setDraft({ ...draft, fields: rest }); }} className="text-slate-400 hover:text-rose-600"><Trash2 className="h-3.5 w-3.5" /></button></td>}
            </tr>
          ))}
        </tbody>
      </table>
      {canEdit ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="ghost" className="text-xs" onClick={() => { const name = window.prompt("Canonical field name (e.g. goal)"); if (name && /^[a-z_]{2,40}$/.test(name)) setDraft({ ...draft, fields: { ...draft.fields, [name]: { param: name, macro: name, required: false, kind: "macro" } } }); }}><Plus className="h-3.5 w-3.5" />Add field</Button>
          <Button variant="secondary" className="text-xs" loading={saving} onClick={() => save(false)}><Save className="h-3.5 w-3.5" />Save</Button>
          <Button variant="ghost" className="text-xs" onClick={() => save(true)}>Save as copy</Button>
        </div>
      ) : <p className="mt-3 text-[11px] text-slate-400">Admins can edit the macro registry.</p>}
      {err && <div className="mt-2"><ErrorState error={err} /></div>}
      {saving && <Spinner label="Saving…" />}
    </Card>
  );
}
