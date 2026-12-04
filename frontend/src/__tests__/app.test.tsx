import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../App";
import { InvestigationView } from "../components/InvestigationView";
import { session } from "../services/api";
import type { Investigation } from "../types";
import { loginAs, mockFetch, renderWithProviders } from "./helpers";

const overview = {
  data_origin: "synthetic",
  data_window: { start: "2026-11-01", end: "2026-11-30T23:59:00" },
  kpis: { campaigns_monitored: 10, clicks_analyzed: 14845, conversions_analyzed: 955, missing_conversion_alerts: 19, postback_failures: 33,
    advertiser_postbacks_rejected: 20, publisher_postbacks_failed: 13, duplicate_transactions: 1, campaigns_requiring_investigation: 4,
    overall_tracking_health: 74, advertiser_postback_success_pct: 97.9, publisher_postback_success_pct: 98.5, traffic_segments_flagged: 2 },
  series: [{ day: "2026-11-01", clicks: 500, conversions: 30, adv_postback_success_pct: 100, pub_postback_success_pct: 100, anomaly_signals: 0 }],
  campaign_cvr: [{ campaign_id: "CMP001", name: "FinSave", cvr_pct: 6, recent_cvr_pct: 1, baseline_cvr_pct: 7, status: "critical", health_score: 20 }],
  severity_distribution: [{ severity: "critical", count: 1 }, { severity: "high", count: 3 }, { severity: "medium", count: 2 }, { severity: "low", count: 1 }],
  alerts: [{ type: "campaign", severity: "critical", title: "CMP001: Conversion rate down 87%", detail: "CVR fell", link: "/campaigns?c=CMP001" }],
};

const inv: Investigation = {
  id: "abc", intent: "ATTRIBUTION_INVESTIGATION", workflow: "click_lifecycle", title: "Attribution investigation - click CLK102",
  summary: "Advertiser postback APB-1 arrived without the click_id parameter.", entities: { click_id: "CLK102", campaign_id: "CMP001" },
  severity: "high", confidence: "high", issue_category: "Missing click ID in advertiser postback",
  issues: [{ code: "MISSING_CLICK_ID", category: "Missing click ID in advertiser postback", title: "Missing click ID", description: "d", severity: "high", kind: "fact", evidence_refs: [] }],
  checks: [
    { step: 1, key: "click_exists", title: "Click generated", status: "pass", detail: "ok", evidence_refs: [] },
    { step: 5, key: "postback_click_id", title: "Postback contains click ID", status: "fail", detail: "found in p1", evidence_refs: [] },
  ],
  evidence: [{ source: "advertiser_postbacks", reference: "apb:APB-1", label: "Advertiser postback APB-1", kind: "fact", data: { raw_query_masked: "p1=CLK102&security_token=ab****yz" } }],
  metrics: {}, tables: {}, recommended_actions: ["Verify the advertiser postback URL"], timestamps: {},
  root_cause: { summary: "Macro mapping error (hypothesis)", confirmed_facts: ["Postback had no click_id"], probable_causes: [{ cause: "Macro mapping error", confidence: "high", supporting_evidence: [] }],
    alternative_explanations: ["Template change"], missing_evidence: ["Template"], recommended_actions: [], confidence: "high" },
  ai: { source: "demo", note: "Deterministic demo mode" }, data_origin: "synthetic",
};

beforeEach(() => {
  session.clear();
  vi.unstubAllGlobals();
});

describe("authentication & navigation", () => {
  it("redirects to login when unauthenticated and logs in", async () => {
    mockFetch({
      "/auth/login": { access_token: "tok", expires_at: 0, user: { id: 2, email: "analyst@demo.sentinel", full_name: "Ravi", role: "analyst", tenant_id: 1, tenant_name: "Demo" } },
      "/ai/status": { mode: "demo", model: null, note: "demo" },
      "/dashboard/overview": overview,
    });
    renderWithProviders(<App />, "/");
    expect(await screen.findByTestId("login-form")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("login-submit"));
    expect(await screen.findByTestId("kpi-grid")).toBeInTheDocument();
    expect(session.token()).toBe("tok");
  });

  it("shows login errors", async () => {
    mockFetch({ "/auth/login": () => new Response(JSON.stringify({ detail: "Invalid email or password" }), { status: 401, headers: { "content-type": "application/json" } }) });
    renderWithProviders(<App />, "/login");
    await userEvent.click(await screen.findByTestId("login-submit"));
    expect(await screen.findByTestId("error-state")).toHaveTextContent("Invalid email or password");
  });

  it("renders all ten navigation items and the demo-mode indicator", async () => {
    loginAs();
    mockFetch({ "/ai/status": { mode: "demo", model: null, note: "demo" }, "/dashboard/overview": overview });
    renderWithProviders(<App />, "/");
    for (const id of ["overview", "command-center", "attribution", "postbacks", "campaigns", "traffic", "reconciliation", "qa", "history", "settings"]) {
      expect(screen.getAllByTestId(`nav-${id}`).length).toBeGreaterThan(0);
    }
    expect(await screen.findByTestId("ai-mode-indicator")).toHaveTextContent("Demo mode");
    expect(screen.getByTestId("synthetic-badge")).toBeInTheDocument();
  });
});

describe("dashboard", () => {
  it("loads KPIs from the API", async () => {
    loginAs();
    mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/dashboard/overview": overview });
    renderWithProviders(<App />, "/");
    expect(await screen.findByTestId("kpi-clicks")).toHaveTextContent("14,845");
    expect(screen.getByTestId("kpi-duplicates")).toHaveTextContent("1");
    expect(screen.getByTestId("alerts-card")).toHaveTextContent("CMP001: Conversion rate down 87%");
  });

  it("shows an error state with retry when the API fails", async () => {
    loginAs();
    mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/dashboard/overview": () => new Response(JSON.stringify({ detail: "Internal server error" }), { status: 500, headers: { "content-type": "application/json" } }) });
    renderWithProviders(<App />, "/");
    const err = await screen.findByTestId("error-state");
    expect(err).toHaveTextContent("Internal server error");
    expect(within(err).getByText("Retry")).toBeInTheDocument();
  });
});

describe("investigation rendering", () => {
  it("separates facts, hypotheses, lifecycle and masked evidence", async () => {
    renderWithProviders(<InvestigationView inv={inv} />);
    expect(screen.getByTestId("issue-category")).toHaveTextContent("Missing click ID in advertiser postback");
    expect(screen.getByTestId("confirmed-facts")).toHaveTextContent("Postback had no click_id");
    expect(screen.getByTestId("root-cause-summary")).toHaveTextContent("hypothesis");
    expect(screen.getByTestId("check-postback_click_id")).toHaveAttribute("data-status", "fail");
    expect(screen.getByTestId("ai-source-badge")).toHaveTextContent("Demo mode");
    fireEvent.click(screen.getByText("Advertiser postback APB-1"));
    expect(screen.getByText(/ab\*\*\*\*yz/)).toBeInTheDocument();
  });
});

describe("attribution detective & command center", () => {
  it("investigates a click ID", async () => {
    loginAs();
    const f = mockFetch({
      "/ai/status": { mode: "demo", note: "" },
      "/campaigns": { items: [], total: 0, page: 1, page_size: 200 },
      "/publishers": [],
      "/attribution/clicks": { items: [{ click_id: "CLK102", campaign_id: "CMP001", publisher_id: "PUB001", clicked_at: "2026-11-28T09:15:00", outcome: "rejected_postback" }], total: 1, page: 1, page_size: 10 },
      "/attribution/investigate": inv,
    });
    renderWithProviders(<App />, "/attribution");
    await userEvent.type(await screen.findByTestId("click-id-input"), "CLK102");
    await userEvent.click(screen.getByTestId("investigate-button"));
    expect(await screen.findByTestId("issue-category")).toHaveTextContent("Missing click ID");
    const call = f.mock.calls.find(([u]) => String(u).includes("/attribution/investigate"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ click_id: "CLK102" });
  });

  it("filters clicks by campaign", async () => {
    loginAs();
    const f = mockFetch({
      "/ai/status": { mode: "demo", note: "" },
      "/campaigns": { items: [{ campaign_id: "CMP001", name: "FinSave" }], total: 1, page: 1, page_size: 200 },
      "/publishers": [],
      "/attribution/clicks": { items: [], total: 0, page: 1, page_size: 10 },
    });
    renderWithProviders(<App />, "/attribution");
    await waitFor(() => expect(screen.getByRole("option", { name: "CMP001 · FinSave" })).toBeInTheDocument());
    await userEvent.selectOptions(screen.getByTestId("campaign-filter"), "CMP001");
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u).includes("campaign_id=CMP001"))).toBe(true));
  });

  it("asks the command center a suggested question", async () => {
    loginAs();
    mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/ai/chat": { conversation_id: "c".repeat(32), intent: { intent: "ATTRIBUTION_INVESTIGATION", workflow: "click_lifecycle", source: "demo", rationale: "click" }, investigation: inv } });
    renderWithProviders(<App />, "/command-center");
    await userEvent.click(await screen.findByText("Investigate click ID CLK102"));
    expect(await screen.findByTestId("investigation-result")).toBeInTheDocument();
    expect(screen.getByTestId("chat-answer")).toHaveTextContent("Missing click ID");
  });
});

describe("reconciliation upload", () => {
  it("rejects non-CSV files client-side and uploads CSVs", async () => {
    loginAs();
    const run = { id: "r".repeat(32), source: "upload", created_at: "2026-12-01T00:00:00", advertiser_filename: "a.csv", platform_filename: "p.csv",
      summary: { advertiser_rows: 2, advertiser_unique_transactions: 2, platform_rows: 1, platform_unique_transactions: 1, platform_approved_rows: 1, matched_approved: 1,
        discrepancy: 1, discrepancy_pct: 50, breakdown: [{ key: "unknown", label: "Unknown reason", count: 1 }], findings: [{ key: "revenue_mismatch", label: "Revenue mismatch", count: 1 }],
        revenue_difference_total: "5.00", payout_difference_total: "0.00", advertiser_revenue_total: "10", platform_revenue_total: "5", note: "" },
      items: [{ transaction_id: "T-2", category: "unknown", label: "Unknown reason", kind: "discrepancy", detail: "no click" }] };
    const f = mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/reconciliation/run": run, "/reconciliation": { items: [], total: 0, page: 1, page_size: 20 } });
    renderWithProviders(<App />, "/reconciliation");
    const adv = await screen.findByTestId("adv-file");
    await userEvent.upload(adv, new File(["x"], "bad.txt", { type: "text/plain" }), { applyAccept: false });
    expect(await screen.findByTestId("error-state")).toHaveTextContent("Only .csv files");
    await userEvent.upload(adv, new File(["transaction_id,revenue\nT-1,1\n"], "a.csv", { type: "text/csv" }));
    await userEvent.upload(screen.getByTestId("plat-file"), new File(["transaction_id,status,revenue\nT-1,approved,1\n"], "p.csv", { type: "text/csv" }));
    await userEvent.click(screen.getByTestId("run-reconciliation"));
    expect(await screen.findByTestId("recon-discrepancy")).toHaveTextContent("1");
    const call = f.mock.calls.find(([u]) => String(u).includes("/reconciliation/run"));
    expect(call?.[1]?.body).toBeInstanceOf(FormData);
  });
});

describe("responsive layout", () => {
  it("has a mobile navigation toggle", async () => {
    loginAs();
    mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/dashboard/overview": overview });
    renderWithProviders(<App />, "/");
    const toggle = screen.getByTestId("mobile-nav-toggle");
    const before = screen.getAllByTestId("nav-overview").length;
    await userEvent.click(toggle);
    expect(screen.getAllByTestId("nav-overview").length).toBe(before + 1);
  });
});
