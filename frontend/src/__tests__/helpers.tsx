import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../hooks/useAuth";
import { session } from "../services/api";
import type { User } from "../types";

export const analyst = { id: 2, email: "analyst@demo.sentinel", full_name: "Ravi Analyst", role: "analyst" as const, tenant_id: 1, tenant_name: "Demo" };

export function loginAs(user: User = analyst) {
  session.set("test-token", user);
}

export function renderWithProviders(ui: ReactElement, route = "/") {
  return render(<MemoryRouter initialEntries={[route]}><AuthProvider>{ui}</AuthProvider></MemoryRouter>);
}

type Handler = (url: string, init?: RequestInit) => unknown;

export function mockFetch(routes: Record<string, Handler | unknown>) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const key = Object.keys(routes).find((k) => url.includes(k));
    if (!key) return new Response(JSON.stringify({ detail: `unmocked ${url}` }), { status: 404, headers: { "content-type": "application/json" } });
    const v = routes[key];
    const body = typeof v === "function" ? (v as Handler)(url, init) : v;
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}
