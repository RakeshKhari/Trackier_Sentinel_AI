import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Spinner } from "./components/ui";
import { useAuth } from "./hooks/useAuth";
import { AppLayout } from "./layouts/AppLayout";
import Login from "./pages/Login";

const Overview = lazy(() => import("./pages/Overview"));
const CommandCenter = lazy(() => import("./pages/CommandCenter"));
const AttributionDetective = lazy(() => import("./pages/AttributionDetective"));
const PostbackValidator = lazy(() => import("./pages/PostbackValidator"));
const CampaignHealth = lazy(() => import("./pages/CampaignHealth"));
const TrafficIntelligence = lazy(() => import("./pages/TrafficIntelligence"));
const Reconciliation = lazy(() => import("./pages/Reconciliation"));
const QAGuardian = lazy(() => import("./pages/QAGuardian"));
const InvestigationHistory = lazy(() => import("./pages/InvestigationHistory"));
const Settings = lazy(() => import("./pages/Settings"));

function RequireAuth({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const loc = useLocation();
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Suspense fallback={<Spinner />}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route element={<RequireAuth><AppLayout /></RequireAuth>}>
          <Route index element={<Overview />} />
          <Route path="command-center" element={<CommandCenter />} />
          <Route path="attribution" element={<AttributionDetective />} />
          <Route path="postbacks" element={<PostbackValidator />} />
          <Route path="campaigns" element={<CampaignHealth />} />
          <Route path="traffic" element={<TrafficIntelligence />} />
          <Route path="reconciliation" element={<Reconciliation />} />
          <Route path="qa" element={<QAGuardian />} />
          <Route path="history" element={<InvestigationHistory />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
