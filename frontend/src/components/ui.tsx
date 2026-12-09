import { motion } from "framer-motion";
import { AlertTriangle, Database, Info, LoaderCircle, Lock, RotateCcw, Server, Sparkles } from "lucide-react";
import { Component, createContext, useCallback, useContext, useState, type ButtonHTMLAttributes, type ErrorInfo, type ReactNode } from "react";
import type { Source } from "../lib/api";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

export function Card({ children, className, title, actions, testId }: { children: ReactNode; className?: string; title?: ReactNode; actions?: ReactNode; testId?: string }) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: "easeOut" }}
      data-testid={testId}
      className={cx("rounded-xl border border-border bg-card p-4 shadow-sm", className)}
    >
      {(title || actions) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-[length:var(--text-ui-md)] font-bold">{title}</h2>}
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </motion.section>
  );
}

const SOURCE_META: Record<string, { label: string; cls: string; icon: ReactNode; tip: string }> = {
  lakebase: { label: "Lakebase", cls: "border-success/40 bg-success/10 text-success", icon: <Database size={12} />, tip: "Served from the Lakebase serving copy / workflow tables" },
  warehouse: { label: "Unity Catalog", cls: "border-info/40 bg-info/10 text-info", icon: <Server size={12} />, tip: "Served live from the SQL warehouse (Unity Catalog gold)" },
  catalog: { label: "Model catalog", cls: "border-info/40 bg-info/10 text-info", icon: <Info size={12} />, tip: "Built from the governed model definitions" },
  synthetic: { label: "Synthetic (degraded)", cls: "border-warning/50 bg-warning/15 text-warning", icon: <AlertTriangle size={12} />, tip: "Live stores unreachable: showing the bundled synthetic snapshot" },
};

export function SourcePill({ source, note }: { source?: Source | string | null; note?: string | null }) {
  if (!source) return null;
  const m = SOURCE_META[source] ?? SOURCE_META.synthetic;
  return (
    <span data-testid="source-pill" data-source={source} title={note ? `${m.tip}. ${note}` : m.tip}
      className={cx("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[length:var(--text-ui-xs)] font-semibold", m.cls)}>
      {m.icon}
      {m.label}
    </span>
  );
}

export function PageHeader({ title, subtitle, source, note, actions, restricted }: {
  title: string; subtitle?: ReactNode; source?: Source | string | null; note?: string | null; actions?: ReactNode; restricted?: boolean;
}) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-[length:var(--text-ui-2xl)] font-extrabold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 max-w-4xl text-[length:var(--text-ui-base)] text-muted-foreground">{subtitle}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {restricted && (
          <span className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[length:var(--text-ui-xs)] text-muted-foreground" title="Your role does not see prices or values">
            <Lock size={12} /> values restricted
          </span>
        )}
        <SourcePill source={source} note={note} />
        {actions}
      </div>
    </div>
  );
}

export function Btn({ variant = "secondary", busy, icon, children, className, type = "button", ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; busy?: boolean; icon?: ReactNode }) {
  const v = {
    primary: "border-primary bg-primary text-primary-foreground hover:opacity-90",
    secondary: "border-border bg-card text-foreground hover:bg-muted",
    ghost: "border-transparent bg-transparent text-foreground hover:bg-muted",
    danger: "border-destructive/60 bg-destructive/15 text-destructive hover:bg-destructive/25",
  }[variant];
  return (
    <button type={type} disabled={rest.disabled || busy} aria-busy={busy || undefined}
      className={cx("inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md border px-3 py-1.5 text-[length:var(--text-ui-sm)] font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50", v, className)} {...rest}>
      {busy ? <LoaderCircle size={14} className="animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

export function Kpi({ label, value, sub, tone = "default", icon, testId }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "default" | "primary" | "success" | "warning" | "danger" | "info"; icon?: ReactNode; testId?: string }) {
  const toneCls = { default: "text-foreground", primary: "text-primary", success: "text-success", warning: "text-warning", danger: "text-destructive", info: "text-info" }[tone];
  return (
    <motion.div whileHover={{ y: -2 }} transition={{ type: "spring", stiffness: 500, damping: 30 }} data-testid={testId}
      className="rounded-xl border border-border bg-card p-4">
      <div className="flex items-center justify-between text-[length:var(--text-ui-xs)] font-semibold uppercase tracking-wide text-muted-foreground">
        <span>{label}</span>
        {icon}
      </div>
      <div className={cx("mt-1.5 text-[length:var(--text-ui-xl)] font-extrabold tabular-nums", toneCls)}>{value}</div>
      {sub && <div className="mt-0.5 text-[length:var(--text-ui-sm)] text-muted-foreground">{sub}</div>}
    </motion.div>
  );
}

const STATUS_CLS: Record<string, string> = {
  Created: "bg-muted text-muted-foreground border-border",
  Confirmed: "bg-info/15 text-info border-info/40",
  "Delivery created": "bg-violet/15 text-violet border-violet/40",
  "Partially shipped": "bg-warning/15 text-warning border-warning/40",
  "Fully shipped / in transit": "bg-primary/15 text-primary border-primary/40",
  "Partially received": "bg-[hsl(var(--db-teal)/.15)] text-[hsl(var(--db-teal))] border-[hsl(var(--db-teal)/.4)]",
  Completed: "bg-success/15 text-success border-success/40",
  "Administratively closed": "bg-muted text-foreground border-border",
  Cancelled: "bg-destructive/10 text-destructive border-destructive/40",
  Open: "bg-warning/15 text-warning border-warning/40",
  "In progress": "bg-info/15 text-info border-info/40",
  Resolved: "bg-success/15 text-success border-success/40",
  Dismissed: "bg-muted text-muted-foreground border-border",
  PASS: "bg-success/15 text-success border-success/40",
  FAIL: "bg-destructive/15 text-destructive border-destructive/40",
  SIMULATED: "bg-warning/15 text-warning border-warning/40",
  SENT: "bg-success/15 text-success border-success/40",
  FAILED: "bg-destructive/15 text-destructive border-destructive/40",
  Pending: "bg-muted text-muted-foreground border-border",
  Approved: "bg-success/15 text-success border-success/40",
  Overridden: "bg-info/15 text-info border-info/40",
  Rejected: "bg-destructive/10 text-destructive border-destructive/40",
};

export function Badge({ children, tone, className, title }: { children: ReactNode; tone?: string; className?: string; title?: string }) {
  const cls = STATUS_CLS[tone ?? String(children)] ?? "bg-muted text-foreground border-border";
  return <span title={title} className={cx("inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[length:var(--text-ui-xs)] font-semibold", cls, className)}>{children}</span>;
}

export function PriorityBadge({ p }: { p: string }) {
  const cls = p === "P1" ? "bg-destructive/20 text-destructive border-destructive/50" : p === "P2" ? "bg-warning/15 text-warning border-warning/40" : "bg-muted text-muted-foreground border-border";
  return <span className={cx("inline-flex rounded-md border px-1.5 py-0.5 text-[length:var(--text-ui-xs)] font-extrabold", cls)}>{p}</span>;
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-2" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => <div key={i} className="h-8 animate-pulse rounded-md bg-muted" />)}
    </div>
  );
}

export function ErrorBanner({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-[length:var(--text-ui-sm)]">
      <AlertTriangle size={16} className="mt-0.5 shrink-0 text-destructive" />
      <div className="flex-1">{error}</div>
      {onRetry && <Btn variant="ghost" icon={<RotateCcw size={12} />} onClick={onRetry}>Retry</Btn>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-border p-6 text-center text-[length:var(--text-ui-sm)] text-muted-foreground">{children}</div>;
}

export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.warn("[page error]", error.message, info.componentStack?.split("\n")[1]?.trim());
  }
  componentDidUpdate(prev: { resetKey?: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" data-testid="page-error" className="m-6 rounded-xl border border-destructive/40 bg-destructive/10 p-5">
        <div className="flex items-center gap-2 font-bold"><AlertTriangle size={16} className="text-destructive" /> This page hit an unexpected error</div>
        <p className="mt-1 text-[length:var(--text-ui-sm)] text-muted-foreground">The rest of the app keeps working. {this.state.error.message}</p>
        <Btn className="mt-3" icon={<RotateCcw size={12} />} onClick={() => this.setState({ error: null })}>Try again</Btn>
      </div>
    );
  }
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="flex flex-col gap-1 text-[length:var(--text-ui-sm)]">
      <span className="font-semibold text-muted-foreground">{label}</span>
      {children}
      {hint && <span className="text-[length:var(--text-ui-xs)] text-muted-foreground">{hint}</span>}
    </label>
  );
}

export const inputCls = "rounded-md border border-input bg-background px-2.5 py-1.5 text-[length:var(--text-ui-sm)] text-foreground outline-none focus:border-primary";

export function Select({ value, onChange, options, name, label, allLabel = "All", labels }: {
  value: string; onChange: (v: string) => void; options: string[]; name: string; label: string; allLabel?: string | null; labels?: Record<string, string>;
}) {
  return (
    <Field label={label}>
      <select name={name} aria-label={label} className={inputCls} value={value} onChange={(e) => onChange(e.target.value)}>
        {allLabel !== null && <option value="">{allLabel}</option>}
        {options.map((o) => <option key={o} value={o}>{labels?.[o] ?? o}</option>)}
      </select>
    </Field>
  );
}

type Toast = { id: number; text: string; tone: "ok" | "error" };
const ToastCtx = createContext<(text: string, tone?: "ok" | "error") => void>(() => {});
export function useToast() {
  return useContext(ToastCtx);
}
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: "ok" | "error" = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-[60] flex flex-col gap-2" data-testid="toasts">
        {toasts.map((t) => (
          <motion.div key={t.id} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
            className={cx("pointer-events-auto max-w-sm rounded-lg border px-3 py-2 text-[length:var(--text-ui-sm)] shadow-xl",
              t.tone === "ok" ? "border-success/40 bg-card text-foreground" : "border-destructive/50 bg-card text-destructive")}>
            {t.tone === "ok" ? <Sparkles size={12} className="mr-1 inline text-success" /> : <AlertTriangle size={12} className="mr-1 inline" />}
            {t.text}
          </motion.div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function Bar({ value, max, tone = "primary" }: { value: number; max: number; tone?: "primary" | "success" | "warning" | "danger" }) {
  const w = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  const c = { primary: "bg-primary", success: "bg-success", warning: "bg-warning", danger: "bg-destructive" }[tone];
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
      <motion.div className={cx("h-full rounded-full", c)} initial={{ width: 0 }} animate={{ width: `${w}%` }} transition={{ duration: 0.6, ease: "easeOut" }} />
    </div>
  );
}
