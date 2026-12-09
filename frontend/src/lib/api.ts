import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { AppContext } from "./context";

export type Source = "lakebase" | "warehouse" | "synthetic" | "catalog";
export interface Envelope<T> {
  source: Source;
  data: T;
  note?: string;
  values_restricted?: boolean;
}

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

export const VIEW_AS_KEY = "uc08.viewAs";

export function viewAs(): string | null {
  try {
    return localStorage.getItem(VIEW_AS_KEY);
  } catch {
    return null;
  }
}

function headers(json = false): Record<string, string> {
  const h: Record<string, string> = { Accept: "application/json" };
  const va = viewAs();
  if (va) h["X-View-As-Role"] = va;
  if (json) h["Content-Type"] = "application/json";
  return h;
}

async function parse(r: Response) {
  const text = await r.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!r.ok) {
    const detail = (body as { detail?: unknown })?.detail;
    throw new ApiError(r.status, typeof detail === "string" ? detail : `Request failed (${r.status})`);
  }
  return body;
}

export async function getJson<T>(path: string): Promise<Envelope<T>> {
  const r = await fetch(path, { headers: headers(), credentials: "same-origin" });
  return (await parse(r)) as Envelope<T>;
}

export async function send<T>(method: "POST" | "PUT", path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, { method, headers: headers(true), credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body) });
  return (await parse(r)) as T;
}

export function useApi<T>(path: string | null) {
  const { version } = useContext(AppContext);
  const [state, setState] = useState<{ data: Envelope<T> | null; loading: boolean; error: string | null }>({ data: null, loading: !!path, error: null });
  const seq = useRef(0);
  const load = useCallback(async () => {
    if (!path) return;
    const n = ++seq.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const d = await getJson<T>(path);
      if (n === seq.current) setState({ data: d, loading: false, error: null });
    } catch (e) {
      if (n === seq.current) setState((s) => ({ ...s, loading: false, error: e instanceof Error ? e.message : String(e) }));
    }
  }, [path]);
  useEffect(() => {
    void load();
  }, [load, version]);
  return { ...state, reload: load };
}
