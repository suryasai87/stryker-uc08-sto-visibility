import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeftRight, BellRing, BookOpen, ChevronsLeft, ChevronsRight, Database, Gauge, Map as MapIcon, Menu, Moon, Scale, Search, Settings2,
  ShieldAlert, Sun, Truck, Workflow, X,
} from "lucide-react";
import { useContext, useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { AppContext } from "../lib/context";
import { cx } from "./ui";

export const NAV = [
  { to: "/how-it-works", label: "How It Works", icon: Workflow },
  { to: "/", label: "Overview", icon: Gauge },
  { to: "/stos", label: "STO Explorer", icon: Search },
  { to: "/in-transit", label: "In-Transit Monitor", icon: Truck },
  { to: "/lanes", label: "Plant Lanes", icon: MapIcon },
  { to: "/exceptions", label: "Exceptions", icon: ShieldAlert },
  { to: "/notifications", label: "Notifications", icon: BellRing },
  { to: "/reconciliation", label: "Reconciliation", icon: Scale },
  { to: "/metrics", label: "Metric Dictionary", icon: BookOpen },
  { to: "/data-model", label: "Data Model", icon: Database },
  { to: "/admin", label: "Admin", icon: Settings2 },
];

const COLLAPSE_KEY = "uc08.sidebarCollapsed";

function Nav({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  return (
    <nav aria-label="Main" className="flex flex-col gap-0.5 p-2">
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink key={to} to={to} end={to === "/"} onClick={onNavigate} title={collapsed ? label : undefined}
          className={({ isActive }) => cx("group relative flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[length:var(--text-ui-sm)] font-semibold transition-colors",
            isActive ? "text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
          {({ isActive }) => (
            <>
              {isActive && <motion.span layoutId="nav-active" className="absolute inset-0 rounded-lg bg-primary/12 ring-1 ring-primary/30" transition={{ type: "spring", stiffness: 500, damping: 30 }} />}
              <Icon size={17} className="relative shrink-0" />
              {!collapsed && <span className="relative truncate">{label}</span>}
            </>
          )}
        </NavLink>
      ))}
    </nav>
  );
}

export default function Shell({ children }: { children: ReactNode }) {
  const { me, setViewAs, theme, toggleTheme } = useContext(AppContext);
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [mobile, setMobile] = useState(false);
  const loc = useLocation();
  useEffect(() => {
    try {
      localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0");
    } catch {
      /* storage unavailable */
    }
  }, [collapsed]);
  useEffect(() => {
    setMobile(false);
  }, [loc.pathname]);

  const realAdmin = !!me && me.roles.includes("admin");
  return (
    <div className="flex h-full flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-sidebar px-3">
        <button className="rounded-md p-1.5 hover:bg-muted md:hidden" aria-label="Open navigation" onClick={() => setMobile(true)}><Menu size={18} /></button>
        <div className="flex items-center gap-2">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-primary/15 text-primary"><ArrowLeftRight size={17} /></div>
          <div className="leading-tight">
            <div className="text-[length:var(--text-ui-md)] font-extrabold">STO Visibility</div>
            <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">Stryker · stock transfer orders end to end</div>
          </div>
        </div>
        <div className="ml-auto flex items-center gap-2">
          {realAdmin && (
            <label className="flex items-center gap-1.5 text-[length:var(--text-ui-xs)] text-muted-foreground">
              <span className="hidden sm:inline">View as</span>
              <select name="view-as" aria-label="View as role" data-testid="view-as"
                className="rounded-md border border-input bg-background px-2 py-1 text-[length:var(--text-ui-sm)] text-foreground"
                value={me?.view_as ?? ""} onChange={(e) => setViewAs(e.target.value || null)}>
                <option value="">Admin (me)</option>
                {Object.entries(me?.roles_catalog ?? {}).filter(([k]) => k !== "admin").map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
          )}
          <button aria-label="Toggle theme" data-testid="theme-toggle" onClick={toggleTheme} className="rounded-md border border-border p-1.5 hover:bg-muted">
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
          {me && (
            <div className="hidden text-right leading-tight sm:block" data-testid="whoami">
              <div className="text-[length:var(--text-ui-sm)] font-semibold">{me.email}</div>
              <div className="text-[length:var(--text-ui-xs)] text-primary">{me.view_as ? `viewing as ${me.role_label}` : me.role_label}</div>
            </div>
          )}
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        <aside className={cx("hidden shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 md:flex", collapsed ? "w-[60px]" : "w-[232px]")}>
          <div className="min-h-0 flex-1 overflow-y-auto"><Nav collapsed={collapsed} /></div>
          <button className="m-2 flex items-center justify-center gap-1 rounded-md border border-border py-1.5 text-[length:var(--text-ui-xs)] text-muted-foreground hover:bg-muted"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} data-testid="sidebar-toggle" onClick={() => setCollapsed((c) => !c)}>
            {collapsed ? <ChevronsRight size={14} /> : <><ChevronsLeft size={14} /> Collapse</>}
          </button>
        </aside>
        <AnimatePresence>
          {mobile && (
            <div className="fixed inset-0 z-40 md:hidden">
              <motion.div className="absolute inset-0 bg-black/40" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setMobile(false)} />
              <motion.aside initial={{ x: -260 }} animate={{ x: 0 }} exit={{ x: -260 }} transition={{ type: "spring", stiffness: 260, damping: 30 }}
                className="absolute inset-y-0 left-0 w-[240px] border-r border-border bg-sidebar">
                <div className="flex justify-end p-2"><button aria-label="Close navigation" onClick={() => setMobile(false)} className="rounded-md p-1 hover:bg-muted"><X size={16} /></button></div>
                <Nav collapsed={false} onNavigate={() => setMobile(false)} />
              </motion.aside>
            </div>
          )}
        </AnimatePresence>
        <main className="min-w-0 flex-1 overflow-y-auto" id="main">
          <div className="mx-auto max-w-[1600px] p-4 md:p-6">{children}</div>
        </main>
      </div>
    </div>
  );
}
