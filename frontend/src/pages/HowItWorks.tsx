import { motion } from "framer-motion";
import { BellRing, Boxes, Database, ExternalLink, GitMerge, Layers, Scale, ShieldAlert, Sparkles, Timer, Users, Workflow, Zap } from "lucide-react";
import FlowDiagram, { type FlowEdge, type FlowNode } from "../components/FlowDiagram";
import { Card, PageHeader } from "../components/ui";
import { useApi } from "../lib/api";

const PRIMARY = "hsl(var(--primary))";
const TEAL = "hsl(var(--db-teal))";
const ORANGE = "hsl(var(--db-orange))";
const LAVA = "hsl(var(--db-lava))";
const VIOLET = "hsl(var(--violet))";
const IC = { size: 15 };

const NODES: FlowNode[] = [
  { id: "sap", x: 0, y: 30, step: 1, title: "SAP S/4HANA", subtitle: "EKKO·EKPO·EKET·EKBE LIKP·LIPS·MATDOC VBRK·VBRP", icon: <Boxes {...IC} />, accent: ORANGE },
  { id: "bronze", x: 245, y: 30, step: 2, title: "Bronze", subtitle: "17 SAP tables as landed CDC versions + a replay", icon: <Layers {...IC} />, accent: ORANGE },
  { id: "silver", x: 490, y: 30, step: 3, title: "Silver", subtitle: "dedup · classify BWART pair each reversal once", icon: <GitMerge {...IC} />, accent: PRIMARY },
  { id: "gold", x: 735, y: 30, step: 4, title: "Gold STO item", subtitle: "requested · dispatched in transit · awaiting", icon: <Database {...IC} />, accent: PRIMARY },
  { id: "recon", x: 980, y: 30, step: 5, title: "Reconciliation", subtitle: "20 checks vs SAP records PASS / FAIL + naive sums", icon: <Scale {...IC} />, accent: TEAL },
  { id: "ref", x: 245, y: 215, title: "Common definitions", subtitle: "movement types · statuses metric dictionary", icon: <Sparkles {...IC} />, accent: VIOLET },
  { id: "job", x: 490, y: 215, title: "Refresh job", subtitle: "serverless · rebuild + verify fails on any FAIL", icon: <Workflow {...IC} />, accent: VIOLET },
  { id: "lakebase", x: 735, y: 215, step: 6, title: "Lakebase", subtitle: "serving copy · exceptions roles · outbox", icon: <Zap {...IC} />, accent: TEAL },
  { id: "app", x: 980, y: 215, step: 7, title: "This app", subtitle: "explorer · in transit lanes · reconciliation", icon: <Timer {...IC} />, accent: PRIMARY },
  { id: "rules", x: 490, y: 400, step: 8, title: "Exception rules", subtitle: "in transit > N days GR reversal pending …", icon: <ShieldAlert {...IC} />, accent: LAVA },
  { id: "outbox", x: 735, y: 400, step: 9, title: "Teams · email", subtitle: "adaptive cards, reminders escalations (outbox)", icon: <BellRing {...IC} />, accent: LAVA },
  { id: "users", x: 980, y: 400, step: 10, title: "People", subtitle: "coordinator · plant finance · viewer", icon: <Users {...IC} />, accent: ORANGE },
];

const EDGES: FlowEdge[] = [
  { from: "sap", to: "bronze", color: ORANGE, dots: 2, label: "CDC" },
  { from: "bronze", to: "silver", color: PRIMARY, dots: 2, label: "dedup" },
  { from: "silver", to: "gold", color: PRIMARY, dots: 2, label: "net" },
  { from: "gold", to: "recon", color: TEAL, dots: 2, label: "prove" },
  { from: "ref", to: "silver", fromSide: "top", toSide: "bottom", color: VIOLET, dots: 2 },
  { from: "job", to: "gold", fromSide: "top", toSide: "bottom", color: VIOLET, dots: 2, dashed: true },
  { from: "gold", to: "lakebase", fromSide: "bottom", toSide: "top", color: TEAL, dots: 3, label: "serving copy" },
  { from: "lakebase", to: "app", color: TEAL, dots: 2 },
  { from: "recon", to: "app", fromSide: "bottom", toSide: "top", color: TEAL, dots: 2 },
  { from: "lakebase", to: "rules", fromSide: "bottom", toSide: "top", color: LAVA, dots: 2, label: "SLA / age" },
  { from: "rules", to: "outbox", color: LAVA, dots: 2 },
  { from: "outbox", to: "users", color: LAVA, dots: 2 },
  { from: "app", to: "users", fromSide: "bottom", toSide: "top", color: ORANGE, dots: 3, label: "approve · override" },
];

const STEPS: [string, string, string][] = [
  ["1–2", "Land SAP as-is", "STO headers/items/schedule lines, PO history, deliveries, material documents and intercompany billing land in bronze with their extract batch. Changed documents land again (CDC) and one connector replay lands some rows twice."],
  ["3", "Conform without double counting", "Keep the latest version per SAP key, classify each movement type (641/643/351/647 issue, 101 receipt), pair every reversal (642/644/102) with the single line it cancels and drop batch-split main items."],
  ["4–5", "One STO item fact, proven", "Each measure is summed per source before joining to the item, so several deliveries or movements never fan out. 20 reconciliation checks recompute every measure from bronze, EKBE and SAP's own counters."],
  ["6–7", "Serve fast, never crash", "Gold is copied to Lakebase for fast lookup; the warehouse and then a labeled snapshot are the fallbacks. Every page shows where its data came from."],
  ["8–10", "Act on exceptions", "Rules flag stock in transit too long, reversals not re-posted, late shipments, closures with stock in transit and missing intercompany invoices. People approve, override or reject the recommendation; owners are notified and SLAs escalate."],
];

type Resources = { host: string | null; groups: { title: string; items: { label: string; value: string; url: string | null }[] }[] };

function WhereItRuns() {
  const { data } = useApi<Resources>("/api/platform/resources");
  const groups = data?.data?.groups ?? [];
  if (!groups.length) return null;
  return (
    <Card title="Where it runs" testId="where-it-runs" actions={<span className="text-[length:var(--text-ui-xs)] text-muted-foreground">Links open in a new tab and use your own permissions</span>}>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {groups.map((g) => (
          <div key={g.title} className="rounded-lg border border-border p-3">
            <div className="mb-2 text-[length:var(--text-ui-xs)] font-bold uppercase tracking-wide text-muted-foreground">{g.title}</div>
            <ul className="space-y-1.5">
              {g.items.map((it) => (
                <li key={it.label + it.value} className="text-[length:var(--text-ui-sm)]">
                  <div className="text-muted-foreground">{it.label}</div>
                  {it.url ? (
                    <a href={it.url} target="_blank" rel="noreferrer" className="mono inline-flex items-center gap-1 break-all text-primary hover:underline">
                      {it.value} <ExternalLink size={11} />
                    </a>
                  ) : (
                    <span className="mono break-all">{it.value}</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

const BRIDGE = [
  { k: "Received", v: 56, c: "hsl(var(--success))" },
  { k: "In transit", v: 19, c: "hsl(var(--primary))" },
  { k: "Awaiting shipment", v: 21, c: "hsl(var(--warning))" },
  { k: "Closed short", v: 4, c: "hsl(var(--muted-foreground))" },
];

export default function HowItWorks() {
  return (
    <div className="space-y-5">
      <PageHeader title="How It Works" subtitle="From SAP stock transfer orders to one governed, reconciled view of what was requested, dispatched, received, in transit and still outstanding." />
      <Card className="!p-4"><FlowDiagram nodes={NODES} edges={EDGES} width={1175} height={510} /></Card>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        {STEPS.map(([n, t, d]) => (
          <Card key={n} className="!p-4">
            <div className="mono text-[length:var(--text-ui-xs)] text-primary">{n}</div>
            <div className="text-[length:var(--text-ui-base)] font-bold">{t}</div>
            <div className="mt-1 text-[length:var(--text-ui-sm)] text-muted-foreground">{d}</div>
          </Card>
        ))}
      </div>
      <Card title="One quantity bridge for every division">
        <p className="mb-3 text-[length:var(--text-ui-sm)] text-muted-foreground">
          Every STO item satisfies <span className="mono text-foreground">requested = received + in transit + awaiting shipment + closed short</span>.
          Outstanding transfer requirement = awaiting shipment + in transit. Division, plant and company code are dimensions, never filters baked into a definition.
        </p>
        <div className="flex h-9 w-full overflow-hidden rounded-lg">
          {BRIDGE.map((b, i) => (
            <motion.div key={b.k} initial={{ width: 0 }} animate={{ width: `${b.v}%` }} transition={{ delay: 0.2 + i * 0.15, duration: 0.6, ease: "easeOut" }}
              className="flex items-center justify-center text-[length:var(--text-ui-xs)] font-bold text-[hsl(var(--background))]" style={{ background: b.c }}>
              {b.k}
            </motion.div>
          ))}
        </div>
      </Card>
      <WhereItRuns />
    </div>
  );
}
