import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../App";
import { BusinessImpact } from "../components/BusinessImpact";
import { DEMO_STEPS } from "../components/DemoGuide";
import { BreakPoint } from "../components/InvestigationView";
import { session } from "../services/api";
import type { LifecycleCheck } from "../types";
import { loginAs, mockFetch, renderWithProviders } from "./helpers";

beforeEach(() => {
  session.clear();
  vi.unstubAllGlobals();
});

const impact = {
  currency: "USD", note: "n",
  items: [
    { key: "unattributed_conversions", label: "Unattributed advertiser-reported conversions", kind: "measured" as const, value: 20, unit: "conversions", money: "824.20", money_label: "advertiser-reported amount", detail: "d", link: "/attribution" },
    { key: "conversion_shortfall", label: "Estimated conversion shortfall", kind: "estimate" as const, value: 53, unit: "conversions", money: null, money_label: null, detail: "Estimate: ...", link: "/campaigns" },
  ],
};

it("business impact shows measured money and labels estimates", () => {
  renderWithProviders(<BusinessImpact impact={impact} />);
  expect(screen.getByTestId("impact-unattributed_conversions")).toHaveTextContent("$824.20");
  const est = screen.getByTestId("impact-conversion_shortfall");
  expect(est).toHaveTextContent("estimate");
  expect(est).toHaveTextContent("≈ 53");
  expect(screen.getByText(/Computed from synthetic tracking records/)).toBeInTheDocument();
});

const mk = (step: number, key: string, status: LifecycleCheck["status"]): LifecycleCheck => ({ step, key, title: `Step ${key}`, status, detail: "d", evidence_refs: [] });

it("break point explains where the lifecycle broke and which steps are consequences", () => {
  renderWithProviders(<BreakPoint checks={[mk(1, "click_exists", "pass"), mk(5, "postback_click_id", "fail"), mk(8, "conversion_status", "fail"), mk(9, "publisher_postback_triggered", "skip")]} />);
  const bp = screen.getByTestId("break-point");
  expect(bp).toHaveTextContent("Broke at step 5 of 4");
  expect(bp).toHaveTextContent("did not carry the click ID");
  expect(bp).toHaveTextContent("Steps 8, 9 are downstream");
});

it("break point celebrates a fully healthy lifecycle", () => {
  renderWithProviders(<BreakPoint checks={[mk(1, "click_exists", "pass"), mk(2, "campaign_mapping", "pass")]} />);
  expect(screen.getByTestId("break-point")).toHaveTextContent("All 2 lifecycle steps passed");
});

it("demo guide lists a timed four-minute script with deep links", async () => {
  expect(DEMO_STEPS.length).toBeGreaterThanOrEqual(6);
  expect(DEMO_STEPS.every((s) => s.link.startsWith("/") && s.say.length > 20)).toBe(true);
  expect(DEMO_STEPS[DEMO_STEPS.length - 1].time <= "4:00").toBe(true);
  loginAs();
  mockFetch({ "/ai/status": { mode: "demo", note: "" }, "/dashboard/overview": () => new Response("{}", { status: 503 }) });
  renderWithProviders(<App />, "/");
  await userEvent.click(await screen.findByTestId("open-demo-guide"));
  expect(screen.getAllByTestId("demo-step")).toHaveLength(DEMO_STEPS.length);
  expect(screen.getByTestId("demo-go-3")).toHaveAttribute("href", "/postbacks?example=mapping&adv=ADV001");
});

it("error state gives an actionable hint for network failures", async () => {
  loginAs();
  vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("network"); }));
  renderWithProviders(<App />, "/");
  expect(await screen.findByTestId("error-state")).toHaveTextContent("Start the backend");
});

it("data source badge distinguishes synthetic data from a Trackier import", async () => {
  const { DataSourceBadge } = await import("../components/ui");
  const { unmount } = renderWithProviders(<DataSourceBadge source={{ type: "synthetic", display: "Synthetic demo data" }} />);
  expect(screen.getByTestId("synthetic-badge")).toHaveTextContent("Synthetic demo data");
  unmount();
  renderWithProviders(<DataSourceBadge source={{ type: "trackier", network: "demo.trackier.io", display: "Trackier data (demo.trackier.io, read-only import)" }} />);
  expect(screen.getByTestId("trackier-badge")).toHaveTextContent("demo.trackier.io");
  expect(screen.queryByTestId("synthetic-badge")).toBeNull();
});

it("trackier integration card shows setup steps and never a key", async () => {
  const { TrackierIntegration } = await import("../components/TrackierIntegration");
  mockFetch({ "/integrations/trackier/status": { api_key_configured: false, network: "demo.trackier.io", tenant_is_trackier: false, read_only: true,
    data_source: { type: "synthetic" }, sync: null, sync_running: false } });
  loginAs();
  renderWithProviders(<TrackierIntegration />);
  expect(await screen.findByTestId("trackier-setup")).toHaveTextContent("Automation → API");
  expect(screen.getByTestId("trackier-integration")).toHaveTextContent("not configured");
});
