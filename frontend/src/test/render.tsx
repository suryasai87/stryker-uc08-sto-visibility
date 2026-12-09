import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import { ToastProvider } from "../components/ui";
import { AppContext, type AppState, type Me } from "../lib/context";
import meFixture from "./fixtures/me.json";

export type Call = { url: string; method: string; body: unknown };

/** A fake fetch serving recorded API responses by path prefix (longest match wins). */
export function installFetch(routes: Record<string, unknown>, overrides: Record<string, { status: number; body: unknown }> = {}) {
  const calls: Call[] = [];
  const keys = Object.keys(routes).sort((a, b) => b.length - a.length);
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const o = overrides[`${method} ${url.split("?")[0]}`];
    if (o) return new Response(JSON.stringify(o.body), { status: o.status, headers: { "Content-Type": "application/json" } });
    const k = keys.find((p) => url.startsWith(p));
    if (!k) return new Response(JSON.stringify({ detail: `no fixture for ${url}` }), { status: 404 });
    return new Response(JSON.stringify(routes[k]), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  return calls;
}

export const ME = (meFixture as { data: Me }).data;

export function renderAt(ui: ReactElement, { path = "/", route = "/", me = ME, theme = "dark" as const } = {}) {
  const value: AppState = { me, version: 0, bump: () => {}, setViewAs: () => {}, theme, toggleTheme: () => {} };
  return render(
    <AppContext.Provider value={value}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes><Route path={route} element={ui} /></Routes>
        </MemoryRouter>
      </ToastProvider>
    </AppContext.Provider>,
  );
}
