export function num(v: unknown): number {
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : 0;
}

export function qty(v: unknown, digits = 0): string {
  if (v === null || v === undefined || v === "") return "–";
  return num(v).toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function usd(v: unknown, compact = false): string {
  if (v === null || v === undefined) return "restricted";
  const n = num(v);
  if (compact) {
    if (Math.abs(n) >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
    if (Math.abs(n) >= 1e3) return `$${(n / 1e3).toFixed(1)}k`;
  }
  return n.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}

export function money(v: unknown, currency: string | null | undefined): string {
  if (v === null || v === undefined) return "restricted";
  const c = currency || "USD";
  try {
    return num(v).toLocaleString("en-US", { style: "currency", currency: c, maximumFractionDigits: c === "JPY" ? 0 : 2 });
  } catch {
    return `${num(v).toFixed(2)} ${c}`;
  }
}

export function day(v: unknown): string {
  if (!v) return "–";
  return String(v).slice(0, 10);
}

export function when(v: unknown): string {
  if (!v) return "–";
  const d = new Date(String(v));
  if (Number.isNaN(d.getTime())) return String(v);
  return d.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

export function pct(a: unknown, b: unknown): number {
  const d = num(b);
  return d > 0 ? Math.min(100, Math.max(0, (num(a) / d) * 100)) : 0;
}
