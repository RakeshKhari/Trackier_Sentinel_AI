import { ShieldHalf } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Button, ErrorState, Input } from "../components/ui";
import { useAuth } from "../hooks/useAuth";
import { session } from "../services/api";

const DEMO = [
  { label: "Analyst", email: "analyst@demo.sentinel", password: "Analyst@123" },
  { label: "Admin", email: "admin@demo.sentinel", password: "Admin@123" },
  { label: "Viewer", email: "viewer@demo.sentinel", password: "Viewer@123" },
  { label: "Tenant B admin", email: "admin@northwind.sentinel", password: "Northwind@123" },
];

export default function Login() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const loc = useLocation() as { state?: { from?: string } };
  const [email, setEmail] = useState("analyst@demo.sentinel");
  const [password, setPassword] = useState("Analyst@123");
  const [error, setError] = useState<Error | null>(null);
  const [expired] = useState(() => session.consumeExpired());
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={loc.state?.from || "/"} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      nav(loc.state?.from || "/", { replace: true });
    } catch (err) {
      setError(err as Error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen">
      <div className="hidden flex-1 flex-col justify-between bg-navy-900 p-12 text-white lg:flex">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-600"><ShieldHalf className="h-6 w-6" /></span>
          <span className="text-lg font-semibold">Trackier Sentinel AI</span>
        </div>
        <div>
          <h1 className="max-w-lg text-4xl font-semibold leading-tight">Every click. Every conversion. Every anomaly. Under AI intelligence.</h1>
          <p className="mt-4 max-w-lg text-slate-400">
            Correlate clicks, postbacks and conversions; validate integrations; detect campaign and traffic anomalies; reconcile
            advertiser reports — with deterministic evidence and Claude-powered explanations.
          </p>
        </div>
        <p className="text-xs text-slate-500">Hackathon MVP · all data shown is synthetic.</p>
      </div>
      <div className="flex flex-1 items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-4" data-testid="login-form">
          <div>
            <h2 className="text-2xl font-semibold text-slate-900">Sign in</h2>
            <p className="mt-1 text-sm text-slate-500">Use a local demo account below.</p>
          </div>
          <Input label="Email" name="email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required data-testid="login-email" />
          <Input label="Password" name="password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required data-testid="login-password" />
          {expired && !error && <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800" data-testid="session-expired">Your session has expired. Please sign in again.</p>}
          {error && <ErrorState error={error} />}
          <Button type="submit" className="w-full" loading={busy} data-testid="login-submit">Sign in</Button>
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <p className="mb-2 text-xs font-medium text-slate-500">Demo credentials (local development only)</p>
            <div className="flex flex-wrap gap-1.5">
              {DEMO.map((d) => (
                <button type="button" key={d.email} onClick={() => { setEmail(d.email); setPassword(d.password); }}
                  className="rounded-md bg-slate-100 px-2 py-1 text-xs text-slate-700 hover:bg-slate-200">{d.label}</button>
              ))}
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
