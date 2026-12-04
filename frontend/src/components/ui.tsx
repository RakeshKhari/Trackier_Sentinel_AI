import clsx from "clsx";
import { AlertTriangle, Bot, Cpu, Inbox, Loader2, RefreshCw } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import type { AIAttribution, Confidence, Severity } from "../types";

export function Card({ children, className, title, action, subtitle, testId }: {
  children: ReactNode; className?: string; title?: ReactNode; subtitle?: ReactNode; action?: ReactNode; testId?: string;
}) {
  return (
    <section className={clsx("rounded-xl border border-slate-200 bg-white shadow-card", className)} data-testid={testId}>
      {(title || action) && (
        <header className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
          <div>
            {title && <h3 className="text-sm font-semibold text-slate-800">{title}</h3>}
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-slate-500">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Button({ variant = "primary", loading, children, className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger"; loading?: boolean;
}) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 disabled:cursor-not-allowed disabled:opacity-60",
        variant === "primary" && "bg-brand-600 text-white hover:bg-brand-700",
        variant === "secondary" && "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50",
        variant === "ghost" && "text-slate-600 hover:bg-slate-100",
        variant === "danger" && "bg-rose-600 text-white hover:bg-rose-700",
        className,
      )}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  );
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement> & { label?: string }) {
  const { label, className, id, ...rest } = props;
  const inputId = id || rest.name;
  return (
    <label className="block text-xs font-medium text-slate-600" htmlFor={inputId}>
      {label && <span className="mb-1 block">{label}</span>}
      <input
        id={inputId}
        {...rest}
        className={clsx("w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 placeholder:text-slate-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100", className)}
      />
    </label>
  );
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement> & { label?: string; options: { value: string; label: string }[] }) {
  const { label, options, className, id, ...rest } = props;
  const sid = id || rest.name;
  return (
    <label className="block text-xs font-medium text-slate-600" htmlFor={sid}>
      {label && <span className="mb-1 block">{label}</span>}
      <select id={sid} {...rest} className={clsx("w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100", className)}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    </label>
  );
}

const SEV_STYLE: Record<string, string> = {
  critical: "bg-rose-100 text-rose-800 ring-rose-200",
  high: "bg-orange-100 text-orange-800 ring-orange-200",
  medium: "bg-amber-100 text-amber-800 ring-amber-200",
  low: "bg-sky-100 text-sky-800 ring-sky-200",
  info: "bg-slate-100 text-slate-700 ring-slate-200",
};

export const SEVERITY_MEANING: Record<string, string> = {
  critical: "Critical: tracking or revenue is broken now and needs immediate action.",
  high: "High: conversions, payouts or partner reporting are affected.",
  medium: "Medium: data-quality or configuration risk; investigate soon.",
  low: "Low: minor or informational deviation.",
  info: "Info: no action required.",
};

export function SeverityBadge({ severity, testId }: { severity: Severity | string; testId?: string }) {
  return (
    <span data-testid={testId} title={SEVERITY_MEANING[severity] || severity} className={clsx("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold uppercase tracking-wide ring-1 ring-inset", SEV_STYLE[severity] || SEV_STYLE.info)}>
      {severity}
    </span>
  );
}

export function ConfidenceBadge({ confidence }: { confidence: Confidence | string }) {
  const bars = confidence === "high" ? 3 : confidence === "medium" ? 2 : 1;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600"
      title={`${confidence} confidence: how strongly the evidence supports the conclusion (capped by deterministic evidence strength). Severity = impact; confidence = certainty.`}>
      <span className="flex items-end gap-0.5">
        {[1, 2, 3].map((b) => (
          <span key={b} className={clsx("w-1 rounded-sm", b <= bars ? "bg-brand-600" : "bg-slate-300")} style={{ height: 4 + b * 3 }} />
        ))}
      </span>
      {confidence} confidence
    </span>
  );
}

const STATUS_STYLE: Record<string, string> = {
  healthy: "bg-emerald-100 text-emerald-800",
  warning: "bg-amber-100 text-amber-800",
  critical: "bg-rose-100 text-rose-800",
  insufficient_data: "bg-slate-100 text-slate-600",
  passed: "bg-emerald-100 text-emerald-800",
  failed: "bg-rose-100 text-rose-800",
  error: "bg-rose-100 text-rose-800",
  skipped: "bg-slate-100 text-slate-600",
  running: "bg-sky-100 text-sky-800",
  Normal: "bg-emerald-100 text-emerald-800",
  Unusual: "bg-sky-100 text-sky-800",
  "Requires investigation": "bg-amber-100 text-amber-800",
  "High-risk pattern": "bg-rose-100 text-rose-800",
  "Insufficient data": "bg-slate-100 text-slate-500",
};

export function StatusPill({ status, testId }: { status: string; testId?: string }) {
  return (
    <span data-testid={testId} className={clsx("inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium", STATUS_STYLE[status] || "bg-slate-100 text-slate-700")}>
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function AISourceBadge({ ai }: { ai?: AIAttribution | null }) {
  if (!ai) return null;
  const claude = ai.source === "claude";
  return (
    <span
      data-testid="ai-source-badge"
      title={ai.note}
      className={clsx(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset",
        claude ? "bg-violet-50 text-violet-700 ring-violet-200" : ai.source === "demo" ? "bg-slate-50 text-slate-600 ring-slate-200" : "bg-amber-50 text-amber-700 ring-amber-200",
      )}
    >
      {claude ? <Bot className="h-3.5 w-3.5" /> : <Cpu className="h-3.5 w-3.5" />}
      {claude ? `Claude · ${ai.model}` : ai.source === "demo" ? "Demo mode · deterministic rules" : "Claude unavailable · demo fallback"}
    </span>
  );
}

export function Stat({ label, value, hint, tone = "default", icon, testId }: {
  label: string; value: ReactNode; hint?: ReactNode; tone?: "default" | "good" | "warn" | "bad"; icon?: ReactNode; testId?: string;
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-card" data-testid={testId}>
      <div className="flex items-center justify-between">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</p>
        {icon && <span className="text-slate-400">{icon}</span>}
      </div>
      <p className={clsx("mt-2 text-2xl font-semibold tabular-nums",
        tone === "good" && "text-emerald-600", tone === "warn" && "text-amber-600", tone === "bad" && "text-rose-600", tone === "default" && "text-slate-900")}>
        {value}
      </p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("animate-pulse rounded-lg bg-slate-200/70", className)} />;
}

export function PageSkeleton({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="space-y-4" role="status" aria-label={label} data-testid="loading">
      <Skeleton className="h-8 w-72" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}</div>
      <div className="grid gap-4 lg:grid-cols-2"><Skeleton className="h-64" /><Skeleton className="h-64" /></div>
      <p className="text-center text-xs text-slate-400">{label}</p>
    </div>
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500" role="status" data-testid="loading">
      <Loader2 className="h-5 w-5 animate-spin text-brand-600" /> {label}
    </div>
  );
}

export function EmptyState({ title, description, icon }: { title: string; description?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50/60 px-6 py-12 text-center" data-testid="empty-state">
      <div className="mb-3 text-slate-400">{icon || <Inbox className="h-8 w-8" />}</div>
      <p className="text-sm font-medium text-slate-700">{title}</p>
      {description && <p className="mt-1 max-w-md text-xs text-slate-500">{description}</p>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: Error & { details?: string[]; status?: number }; onRetry?: () => void }) {
  const hint = error.status === 0 ? "Start the backend with ./scripts/start.sh, then retry."
    : error.status === 403 ? "Your role does not allow this action."
    : error.status === 429 ? "Too many requests in the last minute; wait a moment and retry."
    : error.status && error.status >= 500 ? "The server hit an unexpected error; it was logged with a request ID." : null;
  return (
    <div className="flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800" role="alert" data-testid="error-state">
      <AlertTriangle className="mt-0.5 h-4 w-4 flex-none" />
      <div className="flex-1">
        <p className="font-medium">{error.message}</p>
        {hint && <p className="mt-0.5 text-xs text-rose-700/80">{hint}</p>}
        {error.details && (
          <ul className="mt-1 list-disc pl-4 text-xs">
            {error.details.slice(0, 8).map((d) => <li key={d}>{d}</li>)}
          </ul>
        )}
      </div>
      {onRetry && (
        <button onClick={onRetry} className="inline-flex items-center gap-1 text-xs font-medium underline">
          <RefreshCw className="h-3 w-3" /> Retry
        </button>
      )}
    </div>
  );
}

export function DataTable<T extends Record<string, any>>({ rows, columns, empty = "No rows", onRowClick, testId, rowKey }: {
  rows: T[];
  columns: { key: string; label: string; render?: (row: T) => ReactNode; className?: string }[];
  empty?: string;
  onRowClick?: (row: T) => void;
  testId?: string;
  rowKey?: (row: T, i: number) => string;
}) {
  if (!rows.length) return <EmptyState title={empty} />;
  return (
    <div className="overflow-x-auto" data-testid={testId}>
      <table className="min-w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
            {columns.map((c) => <th key={c.key} className={clsx("whitespace-nowrap px-3 py-2 font-medium", c.className)}>{c.label}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((r, i) => (
            <tr key={rowKey ? rowKey(r, i) : i} onClick={onRowClick ? () => onRowClick(r) : undefined}
              className={clsx("text-slate-700", onRowClick && "cursor-pointer hover:bg-brand-50/60")}>
              {columns.map((c) => (
                <td key={c.key} className={clsx("px-3 py-2 align-top", c.className)}>
                  {c.render ? c.render(r) : formatCell(r[c.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function formatCell(v: unknown): ReactNode {
  if (v === null || v === undefined || v === "") return <span className="text-slate-300">—</span>;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return v.toLocaleString();
  if (typeof v === "object") return <code className="text-xs">{JSON.stringify(v)}</code>;
  const s = String(v);
  if (/^\d{4}-\d{2}-\d{2}T/.test(s)) return fmtDate(s);
  return s;
}

export function fmtDate(s?: string | null) {
  if (!s) return "—";
  const d = new Date(s.endsWith("Z") || s.includes("+") ? s : `${s}Z`);
  if (Number.isNaN(d.getTime())) return s;
  return d.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

export interface DataSourceInfo { type: "synthetic" | "trackier"; network?: string | null; display: string; last_sync_at?: string | null }

/** Shows where the data on screen comes from. Synthetic and imported Trackier data are never confused. */
export function DataSourceBadge({ source }: { source?: DataSourceInfo | null }) {
  if (!source || source.type === "synthetic") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700 ring-1 ring-inset ring-amber-200" data-testid="synthetic-badge">
        Synthetic demo data
      </span>
    );
  }
  return (
    <span title={source.display} data-testid="trackier-badge"
      className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">
      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />Trackier · {source.network} · read-only import
    </span>
  );
}

/** @deprecated kept for compatibility; renders the synthetic badge */
export function SyntheticBanner() {
  return <DataSourceBadge source={null} />;
}
