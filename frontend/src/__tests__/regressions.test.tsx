/**
 * Regression tests for the investigation-intelligence UI and defects found in the QA audit.
 */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../App";
import { InvestigationView } from "../components/InvestigationView";
import { session } from "../services/api";
import type { Investigation } from "../types";
import { analyst, loginAs, mockFetch, renderWithProviders } from "./helpers";

const viewer = { ...analyst, id: 3, email: "viewer@demo.sentinel", role: "viewer" as const };

const reasoned: Investigation = {
  intent: "ATTRIBUTION_INVESTIGATION", workflow: "click_lifecycle", title: "Attribution investigation - click CLK102", summary: "s",
  entities: { click_id: "CLK102" }, severity: "high", confidence: "high", issue_category: "Missing click ID in advertiser postback",
  issues: [], checks: [], evidence: [], metrics: {}, tables: {}, recommended_actions: ["Playbook step"], timestamps: {}, data_origin: "synthetic",
  correlations: [{ id: "corr:changepoint:ADV001", title: "Integration change point", statement: "p1 replaced click_id on 2026-11-25", strength: "strong",
    supports: ["MISSING_CLICK_ID"], contradicts: [], data: {} }],
  root_cause: {
    summary: "Template changed", confirmed_facts: ["fact"], alternative_explanations: [], missing_evidence: [], recommended_actions: [], confidence: "high",
    confidence_rationale: "Evidence strength 8 allows high.", assumptions: ["Records are complete"], correlations_used: ["corr:changepoint:ADV001"],
    next_steps: [{ action: "Ask ADV001 for the live template", purpose: "Confirms H1", priority: "high" }],
    probable_causes: [
      { cause: "Macro mapping error", confidence: "high", supporting_evidence: ["corr:changepoint:ADV001"], contradicting_evidence: [], rationale: "+ new parameter", how_to_confirm: "Read template" },
      { cause: "Click ID not propagated", confidence: "low", supporting_evidence: [], contradicting_evidence: ["corr:rawvalue:ADV001"], rationale: "- contradicted", confidence_capped: true },
    ],
  },
  ai: { source: "demo", note: "demo" },
};


beforeEach(() => {
  session.clear();
  vi.unstubAllGlobals();
});

describe("reasoning presentation", () => {
  it("renders competing hypotheses, correlations, next steps and confidence rationale", () => {
    renderWithProviders(<InvestigationView inv={reasoned} />);
    expect(screen.getAllByTestId("hypothesis")).toHaveLength(2);
    expect(screen.getByText("− corr:rawvalue:ADV001")).toBeInTheDocument();
    expect(screen.getByText("capped by evidence")).toBeInTheDocument();
    expect(screen.getByTestId("correlations")).toHaveTextContent("Integration change point");
    expect(screen.getByTestId("correlations")).toHaveTextContent("used in explanation");
    expect(screen.getByTestId("recommended-actions")).toHaveTextContent("Confirms H1");
    expect(screen.getByTestId("confidence-rationale")).toHaveTextContent("Evidence strength 8");
    expect(screen.getByTestId("assumptions")).toHaveTextContent("Records are complete");
  });
});

describe("audit regressions", () => {
  it("postback validator defaults to the tenant's own profile, not a hardcoded id", async () => {
    loginAs();
    const f = mockFetch({
      "/ai/status": { mode: "demo", note: "" },
      "/postbacks/profiles": [{ id: 7, name: "Tenant B S2S", integration_type: "advertiser", description: "", macro_open: "{", macro_close: "}", require_https: true, fields: {}, is_example: true }],
      "/advertisers": [],
      "/postbacks/validate": { validation: { valid: true, score: 100, url_masked: "", scheme: "https", host: "x", path: "/", profile_id: 7, profile_name: "Tenant B S2S", parameters: [], findings: [], missing_required: [], suggested_url: null, summary: "ok", note: "" }, investigation: null },
    });
    renderWithProviders(<App />, "/postbacks");
    await waitFor(() => expect(screen.getByTestId("profile-select")).toHaveValue("7"));
    await userEvent.click(screen.getByTestId("validate-button"));
    await screen.findByTestId("validation-result");
    const call = f.mock.calls.find(([u]) => String(u).includes("/postbacks/validate"));
    expect(JSON.parse(String(call?.[1]?.body)).profile_id).toBe(7);
  });

  it("viewer traces a click through the read-only endpoint instead of getting a 403", async () => {
    loginAs(viewer);
    const f = mockFetch({
      "/ai/status": { mode: "demo", note: "" }, "/campaigns": { items: [], total: 0, page: 1, page_size: 200 }, "/publishers": [],
      "/ai/suggestions": { questions: [], example_clicks: [] },
      "/attribution/clicks": { items: [], total: 0, page: 1, page_size: 10 },
      "/attribution/CLK102": reasoned,
    });
    renderWithProviders(<App />, "/attribution");
    expect(await screen.findByTestId("viewer-notice")).toBeInTheDocument();
    await userEvent.type(screen.getByTestId("click-id-input"), "CLK102");
    await userEvent.click(screen.getByTestId("investigate-button"));
    expect(await screen.findByTestId("issue-category")).toBeInTheDocument();
    expect(f.mock.calls.some(([u]) => String(u).includes("/attribution/investigate"))).toBe(false);
  });

  it("traffic page loads a read-only report and never POSTs on open", async () => {
    loginAs();
    const report = { filters: {}, totals: { clicks: 5, conversions: 0, unique_ips: 5, countries: 1 }, daily_clicks: [], hourly_clicks_peak_day: [],
      countries: [], user_agents: [], ip_subnets: [], classification_counts: { "Insufficient data": 1 },
      segments: [{ publisher_id: "PUB001", publisher_name: "p", campaign_id: "CMP001", campaign_name: "c", clicks: 5, conversions: 0, cvr_pct: 0, classification: "Insufficient data", signals: [], explanation: "too few" }] };
    const f = mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/campaigns": { items: [], total: 0, page: 1, page_size: 200 }, "/publishers": [], "/traffic/report": report });
    renderWithProviders(<App />, "/traffic");
    expect(await screen.findByTestId("traffic-insufficient")).toBeInTheDocument();
    expect(f.mock.calls.some(([u, init]) => String(u).includes("/traffic/analyze") || init?.method === "POST")).toBe(false);
  });

  it("failed sample download shows an error instead of failing silently", async () => {
    loginAs();
    mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/reconciliation/samples": () => new Response("{}", { status: 404 }), "/reconciliation": { items: [], total: 0, page: 1, page_size: 20 } });
    renderWithProviders(<App />, "/reconciliation");
    await userEvent.click(await screen.findByText("Sample advertiser CSV"));
    expect(await screen.findByTestId("error-state")).toHaveTextContent("Download failed");
  });

  it("investigation history shows detail load errors", async () => {
    loginAs();
    mockFetch({
      "/ai/status": { mode: "demo", note: "" },
      "/investigations/": () => new Response(JSON.stringify({ detail: "Investigation not found" }), { status: 404, headers: { "content-type": "application/json" } }),
      "/investigations": { items: [{ id: "x", query: "q", intent: "GENERAL_HELP", title: "t", severity: "info", ai_source: "demo", created_at: "2026-12-01T00:00:00" }], total: 1, page: 1, page_size: 15 },
    });
    renderWithProviders(<App />, "/history");
    await userEvent.click(await screen.findByText("q"));
    expect(await screen.findByTestId("error-state")).toHaveTextContent("Investigation not found");
  });

  it("insufficient data shows '—' instead of a perfect health score and an empty alert state", async () => {
    loginAs();
    mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/dashboard/overview": {
      data_origin: "synthetic", data_window: { start: "2026-11-20", end: "2026-11-20T16:00:00" },
      kpis: { campaigns_monitored: 1, clicks_analyzed: 5, conversions_analyzed: 0, missing_conversion_alerts: 0, postback_failures: 0, advertiser_postbacks_rejected: 0,
        publisher_postbacks_failed: 0, duplicate_transactions: 0, campaigns_requiring_investigation: 0, overall_tracking_health: null },
      series: [], campaign_cvr: [{ campaign_id: "CMP001", name: "n", status: "insufficient_data", health_score: null }], severity_distribution: [], alerts: [] } });
    renderWithProviders(<App />, "/");
    expect(await screen.findByTestId("kpi-health")).toHaveTextContent("—");
    expect(screen.getByTestId("no-alerts")).toBeInTheDocument();
  });

  it("tells the user when their session expired", async () => {
    loginAs();
    mockFetch({ "/ai/status": () => new Response("{}", { status: 401 }), "/dashboard/overview": () => new Response("{}", { status: 401 }) });
    renderWithProviders(<App />, "/");
    expect(await screen.findByTestId("session-expired")).toBeInTheDocument();
  });
});
