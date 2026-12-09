import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { BrowserRouter, Route, Routes, useLocation } from "react-router-dom";
import Shell from "./components/Shell";
import { ErrorBoundary, Skeleton, ToastProvider } from "./components/ui";
import { getJson, VIEW_AS_KEY } from "./lib/api";
import { AppContext, type Me } from "./lib/context";
import Overview from "./pages/Overview";

const HowItWorks = lazy(() => import("./pages/HowItWorks"));
const StoExplorer = lazy(() => import("./pages/StoExplorer"));
const StoDetail = lazy(() => import("./pages/StoDetail"));
const InTransit = lazy(() => import("./pages/InTransit"));
const Lanes = lazy(() => import("./pages/Lanes"));
const Exceptions = lazy(() => import("./pages/Exceptions"));
const Notifications = lazy(() => import("./pages/Notifications"));
const Reconciliation = lazy(() => import("./pages/Reconciliation"));
const Metrics = lazy(() => import("./pages/Metrics"));
const DataModel = lazy(() => import("./pages/DataModel"));
const Admin = lazy(() => import("./pages/Admin"));

function Routed() {
  const loc = useLocation();
  return (
    <ErrorBoundary resetKey={loc.pathname}>
      <Suspense fallback={<Skeleton rows={6} />}>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/how-it-works" element={<HowItWorks />} />
          <Route path="/stos" element={<StoExplorer />} />
          <Route path="/stos/:ebeln" element={<StoDetail />} />
          <Route path="/in-transit" element={<InTransit />} />
          <Route path="/lanes" element={<Lanes />} />
          <Route path="/exceptions" element={<Exceptions />} />
          <Route path="/notifications" element={<Notifications />} />
          <Route path="/reconciliation" element={<Reconciliation />} />
          <Route path="/metrics" element={<Metrics />} />
          <Route path="/data-model" element={<DataModel />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="*" element={<Overview />} />
        </Routes>
      </Suspense>
    </ErrorBoundary>
  );
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [version, setVersion] = useState(0);
  const [theme, setTheme] = useState<"dark" | "light">(() => (document.documentElement.classList.contains("light") ? "light" : "dark"));
  const bump = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    let alive = true;
    getJson<Me>("/api/me").then((r) => alive && setMe(r.data)).catch(() => alive && setMe(null));
    return () => {
      alive = false;
    };
  }, [version]);

  const setViewAs = useCallback((role: string | null) => {
    try {
      if (role) localStorage.setItem(VIEW_AS_KEY, role);
      else localStorage.removeItem(VIEW_AS_KEY);
    } catch {
      /* storage unavailable */
    }
    setVersion((v) => v + 1);
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const next = t === "dark" ? "light" : "dark";
      document.documentElement.classList.remove("dark", "light");
      document.documentElement.classList.add(next);
      try {
        localStorage.setItem("uc08.theme", next);
      } catch {
        /* storage unavailable */
      }
      return next;
    });
  }, []);

  const value = useMemo(() => ({ me, version, bump, setViewAs, theme, toggleTheme }), [me, version, bump, setViewAs, theme, toggleTheme]);
  return (
    <AppContext.Provider value={value}>
      <ToastProvider>
        <BrowserRouter>
          <Shell>
            <Routed />
          </Shell>
        </BrowserRouter>
      </ToastProvider>
    </AppContext.Provider>
  );
}
