import { motion } from "framer-motion";
import { CheckCircle2, ShieldCheck, XCircle } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Drawer } from "../modules/datamodel/ui";
import { Badge, Card, cx, Empty, ErrorBanner, Kpi, PageHeader, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import { qty, when } from "../lib/format";

interface Check {
  check_id: string; check_order: number; measure: string; description: string; gold_value: number; source_value: number; difference: number;
  tolerance: number; status: string; source_tables: string; source_rule: string; naive_value: number | null; naive_note: string | null; checked_at: string;
}
type Item = Record<string, number | string>;
interface Payload { checks: Check[]; items: Item[]; passed: number; total: number; items_passed: number }
type Rec = Record<string, string | number | boolean | null>;
interface Records { check_id: string; sto_item_key: string; item: Item | null; records: Record<string, Rec[]> }

// For each check: which per-item columns to compare (gold first, then each SAP source).
const ITEM_COLS: Record<string, string[]> = {
  REQ_QTY: ["gold_requested", "src_ekpo_requested"], ITEM_COUNT: ["gold_requested", "src_ekpo_requested"], CONF_QTY: ["gold_confirmed", "src_eket_confirmed"],
  DLV_QTY: ["gold_delivery", "src_lips_delivery", "naive_lips_delivery"], GI_NET: ["gold_shipped", "src_matdoc_gi", "naive_matdoc_gi"],
  GI_EKBE: ["gold_shipped", "src_ekbe_gi"], GI_EKET: ["gold_shipped", "src_eket_issued"], GR_NET: ["gold_received", "src_matdoc_gr"],
  GR_EKBE: ["gold_received", "src_ekbe_gr"], GR_EKET: ["gold_received", "src_eket_received"], IN_TRANSIT: ["gold_in_transit", "src_in_transit"],
  AWAITING: ["gold_requested", "gold_shipped", "src_matdoc_gi"], BALANCE: ["gold_requested", "gold_received", "gold_in_transit"],
  REV_MATCH: ["gold_shipped", "src_matdoc_gi", "gold_received", "src_matdoc_gr"], DUP_MOVEMENTS: ["gold_shipped", "src_matdoc_gi", "naive_matdoc_gi"],
  BILLED_QTY: ["gold_billed", "src_vbrp_billed", "naive_vbrp_billed"], TYPE_CONSISTENCY: ["gold_requested", "src_ekpo_requested"],
  VALUE_USD: ["gold_in_transit", "src_in_transit"], DOC_ROLLUP: ["gold_in_transit", "src_in_transit"], LANE_ROLLUP: ["gold_in_transit", "src_in_transit"],
};
const LABEL: Record<string, string> = {
  gold_requested: "gold requested", src_ekpo_requested: "EKPO", gold_confirmed: "gold confirmed", src_eket_confirmed: "EKET MNG02",
  gold_delivery: "gold delivery", src_lips_delivery: "LIPS (counted)", naive_lips_delivery: "LIPS naive", gold_shipped: "gold dispatched",
  src_matdoc_gi: "MATDOC GI", naive_matdoc_gi: "MATDOC naive", src_ekbe_gi: "EKBE GI", src_eket_issued: "EKET WAMNG", gold_received: "gold received",
  src_matdoc_gr: "MATDOC GR", src_ekbe_gr: "EKBE GR", src_eket_received: "EKET WEMNG", gold_in_transit: "gold in transit", src_in_transit: "GI − GR",
  gold_billed: "gold billed", src_vbrp_billed: "VBRP (effective)", naive_vbrp_billed: "VBRP naive",
};
const HIDE = new Set(["_ingest_ts"]);

function RecordsDrawer({ check, itemKey, onClose }: { check: string; itemKey: string; onClose: () => void }) {
  const { data, loading, error } = useApi<Records>(`/api/reconciliation/records?check_id=${check}&sto_item_key=${itemKey}`);
  const r = data?.data;
  return (
    <Drawer open onClose={onClose} width={980} title={`SAP records behind ${itemKey}`} subtitle={`Check ${check} · ${data?.source === "warehouse" ? "live from Unity Catalog bronze" : data?.source ?? ""}`} testId="records-drawer">
      {error && <ErrorBanner error={error} />}
      {loading && !r ? <Skeleton rows={6} /> : r && (
        <div className="space-y-4">
          <p className="text-[length:var(--text-ui-sm)] text-muted-foreground">Every row as it landed in bronze. Rows marked <span className="font-bold text-warning">excluded</span> are what a naive sum would count twice.</p>
          {Object.entries(r.records).map(([kind, rows]) => (
            <div key={kind}>
              <div className="mb-1 text-[length:var(--text-ui-sm)] font-bold uppercase">{kind}</div>
              {rows.length === 0 ? <Empty>No {kind} rows for this item.</Empty> : (
                <div className="overflow-x-auto">
                  <table className="data w-full text-[length:var(--text-ui-xs)]" data-testid={`records-${kind}`}>
                    <thead><tr><th>Counted?</th>{Object.keys(rows[0]).filter((k) => !k.startsWith("_") || k === "_extract_batch").filter((k) => !HIDE.has(k)).map((k) => <th key={k}>{k}</th>)}<th>Why</th></tr></thead>
                    <tbody>
                      {rows.map((row, i) => (
                        <tr key={i} className={row._counted ? "" : "bg-warning/10"}>
                          <td>{row._counted ? <CheckCircle2 size={13} className="text-success" /> : <span className="font-bold text-warning">excluded</span>}</td>
                          {Object.entries(row).filter(([k]) => (!k.startsWith("_") || k === "_extract_batch") && !HIDE.has(k)).map(([k, v]) => <td key={k} className="mono">{String(v ?? "")}</td>)}
                          <td>{String(row._reason)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </Drawer>
  );
}

export default function Reconciliation() {
  const { data, loading, error, reload } = useApi<Payload>("/api/reconciliation");
  const [sel, setSel] = useState<string>("GI_NET");
  const [drill, setDrill] = useState<string | null>(null);
  const d = data?.data;
  const check = d?.checks.find((c) => c.check_id === sel);
  const cols = ITEM_COLS[sel] ?? ["gold_shipped", "src_matdoc_gi"];
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  return (
    <div className="space-y-4">
      <PageHeader title="Reconciliation" source={data?.source} note={data?.note}
        subtitle="Each gold measure recomputed straight from the SAP records in bronze (movements by type, PO history, SAP's own schedule-line counters, delivery and billing quantities), with PASS/FAIL. The naive column shows what a duplicate-prone sum would have reported." />
      {loading && !d ? <Skeleton rows={8} /> : d && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Kpi testId="recon-passed" label="Checks passed" value={`${d.passed} / ${d.total}`} tone={d.passed === d.total ? "success" : "danger"} icon={<ShieldCheck size={15} />} />
            <Kpi label="STO items reconciled" value={`${d.items_passed} / ${d.items.length}`} tone={d.items_passed === d.items.length ? "success" : "danger"} sub="11 comparisons per item" />
            <Kpi label="Duplicates neutralised" value={qty((d.checks.find((c) => c.check_id === "DUP_MOVEMENTS")?.naive_value ?? 0) - (d.checks.find((c) => c.check_id === "DUP_MOVEMENTS")?.gold_value ?? 0))} sub="landed rows not counted (replays, non-STO)" tone="warning" />
            <Kpi label="Checked at" value={<span className="text-[length:var(--text-ui-base)]">{when(d.checks[0]?.checked_at)}</span>} />
          </div>
          <Card title="Measure checks" testId="recon-checks">
            <div className="overflow-x-auto">
              <table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>Check</th><th>Measure</th><th>What is compared</th><th className="num">Gold</th><th className="num">SAP records</th><th className="num">Diff</th><th>Result</th><th className="num">Naive sum</th><th>Trap neutralised</th></tr></thead>
                <tbody>
                  {d.checks.map((c, i) => (
                    <motion.tr key={c.check_id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: i * 0.02 }}
                      onClick={() => setSel(c.check_id)} data-testid={`check-${c.check_id}`}
                      className={cx("cursor-pointer", sel === c.check_id && "bg-primary/10")}>
                      <td className="mono font-bold">{c.check_id}</td><td className="mono">{c.measure}</td><td className="!whitespace-normal min-w-[260px]">{c.description}<div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{c.source_tables} · {c.source_rule}</div></td>
                      <td className="num">{qty(c.gold_value, 2)}</td><td className="num">{qty(c.source_value, 2)}</td><td className="num">{qty(c.difference, 2)}</td>
                      <td>{c.status === "PASS" ? <span className="inline-flex items-center gap-1 text-success"><CheckCircle2 size={14} /> PASS</span> : <span className="inline-flex items-center gap-1 text-destructive"><XCircle size={14} /> FAIL</span>}</td>
                      <td className={cx("num", c.naive_value !== null && c.naive_value !== c.source_value && "text-warning font-bold")}>{c.naive_value === null ? "–" : qty(c.naive_value, 2)}</td>
                      <td className="!whitespace-normal min-w-[220px] text-[length:var(--text-ui-xs)] text-muted-foreground">{c.naive_note ?? ""}</td>
                    </motion.tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card title={<>Per-item drill: <span className="mono">{sel}</span>{check ? <span className="ml-2 font-normal text-muted-foreground">{check.description}</span> : null}</>} testId="recon-items">
            <div className="overflow-x-auto">
              <table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>STO item</th>{cols.map((c) => <th key={c} className="num">{LABEL[c] ?? c}</th>)}<th className="num">Mismatches</th><th>Item result</th><th /></tr></thead>
                <tbody>
                  {d.items.map((it) => {
                    const vals = cols.map((c) => Number(it[c] ?? 0));
                    const naiveDiff = cols.some((c) => c.startsWith("naive_") && Number(it[c]) !== Number(it[cols[1]]));
                    return (
                      <tr key={String(it.sto_item_key)} className={naiveDiff ? "bg-warning/5" : ""}>
                        <td className="mono"><Link className="text-primary hover:underline" to={`/stos/${it.sto_number}`}>{it.sto_number}</Link>/{it.sto_item}</td>
                        {cols.map((c, i) => <td key={c} className={cx("num", c.startsWith("naive_") && vals[i] !== vals[1] && "font-bold text-warning")}>{qty(vals[i])}</td>)}
                        <td className="num">{it.mismatch_count}</td><td><Badge>{String(it.status)}</Badge></td>
                        <td><button className="text-[length:var(--text-ui-xs)] font-semibold text-primary hover:underline" data-testid={`drill-${it.sto_item_key}`} onClick={() => setDrill(String(it.sto_item_key))}>SAP records</button></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
      {drill && <RecordsDrawer check={sel} itemKey={drill} onClose={() => setDrill(null)} />}
    </div>
  );
}
