import clsx from "clsx";
import {
  Activity, Bot, PlayCircle, ClipboardCheck, FileSearch, GitCompareArrows, History, LayoutDashboard, LogOut, Menu, Radar, Settings, ShieldHalf, Webhook, X,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { DemoGuide } from "../components/DemoGuide";
import { DataSourceBadge } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";

export const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, testId: "nav-overview" },
  { to: "/command-center", label: "AI Command Center", icon: Bot, testId: "nav-command-center" },
  { to: "/attribution", label: "Attribution Detective", icon: FileSearch, testId: "nav-attribution" },
  { to: "/postbacks", label: "Postback Validator", icon: Webhook, testId: "nav-postbacks" },
  { to: "/campaigns", label: "Campaign Health", icon: Activity, testId: "nav-campaigns" },
  { to: "/traffic", label: "Traffic Intelligence", icon: Radar, testId: "nav-traffic" },
  { to: "/reconciliation", label: "Conversion Reconciliation", icon: GitCompareArrows, testId: "nav-reconciliation" },
  { to: "/qa", label: "QA Release Guardian", icon: ClipboardCheck, testId: "nav-qa" },
  { to: "/history", label: "Investigation History", icon: History, testId: "nav-history" },
  { to: "/settings", label: "Settings", icon: Settings, testId: "nav-settings" },
];

export function AppLayout() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [guide, setGuide] = useState(false);
  const { data: ai } = useAsync(() => api.aiStatus(), []);
  const { data: ds } = useAsync(() => api.dataSource().catch(() => null), []);

  const sidebar = (
    <nav className="flex h-full flex-col">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 shadow-lg shadow-brand-600/30">
          <ShieldHalf className="h-5 w-5 text-white" />
        </span>
        <div>
          <p className="text-sm font-semibold text-white">Trackier Sentinel AI</p>
          <p className="text-[11px] text-slate-400">Tracking intelligence</p>
        </div>
      </div>
      <ul className="flex-1 space-y-0.5 overflow-y-auto px-3">
        {NAV.map((n) => (
          <li key={n.to}>
            <NavLink
              to={n.to}
              end={n.to === "/"}
              data-testid={n.testId}
              onClick={() => setOpen(false)}
              className={({ isActive }) => clsx(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition",
                isActive ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5 hover:text-slate-200",
              )}
            >
              <n.icon className="h-4 w-4" />
              {n.label}
            </NavLink>
          </li>
        ))}
      </ul>
      <div className="border-t border-white/10 p-4">
        <p className="truncate text-sm font-medium text-white">{user?.full_name}</p>
        <p className="truncate text-xs text-slate-400">{user?.email}</p>
        <p className="mt-0.5 truncate text-[11px] text-slate-500">{user?.tenant_name} · <span className="uppercase">{user?.role}</span></p>
        <button onClick={logout} data-testid="logout" className="mt-3 inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-white">
          <LogOut className="h-3.5 w-3.5" /> Sign out
        </button>
      </div>
    </nav>
  );

  return (
    <div className="min-h-screen bg-slate-50">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 bg-navy-900 lg:block">{sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/40" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 bg-navy-900">{sidebar}</aside>
        </div>
      )}
      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur sm:px-6">
          <button className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 lg:hidden" onClick={() => setOpen(!open)} aria-label="Toggle navigation" data-testid="mobile-nav-toggle">
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
          <p className="hidden text-xs text-slate-500 sm:block">Every click. Every conversion. Every anomaly. Under AI intelligence.</p>
          <div className="flex items-center gap-2">
            <button onClick={() => setGuide(true)} data-testid="open-demo-guide"
              className="inline-flex items-center gap-1 rounded-md bg-brand-50 px-2 py-0.5 text-[11px] font-medium text-brand-700 ring-1 ring-inset ring-brand-100 hover:bg-brand-100">
              <PlayCircle className="h-3.5 w-3.5" />Demo guide
            </button>
            <DataSourceBadge source={ds} />
            {ai && (
              <span data-testid="ai-mode-indicator" title={ai.note}
                className={clsx("inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset",
                  ai.mode === "claude" ? "bg-violet-50 text-violet-700 ring-violet-200" : "bg-slate-50 text-slate-600 ring-slate-200")}>
                <span className={clsx("h-1.5 w-1.5 rounded-full", ai.mode === "claude" ? "bg-violet-500" : "bg-slate-400")} />
                {ai.mode === "claude" ? `Claude mode · ${ai.model}` : "Demo mode (no LLM)"}
              </span>
            )}
          </div>
        </header>
        <main className="mx-auto max-w-[1400px] px-4 py-6 sm:px-6">
          <Outlet />
        </main>
        <DemoGuide open={guide} onClose={() => setGuide(false)} />
      </div>
    </div>
  );
}
