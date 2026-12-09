import { motion } from "framer-motion";
import { ArrowLeft, Check, CircleDashed, CornerDownRight, Repeat2, ShieldAlert, Truck, X } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Badge, Card, cx, Empty, ErrorBanner, PageHeader, PriorityBadge, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import { day, money, num, qty, usd } from "../lib/format";
import type { Case, Stage, StoDocument, StoItem } from "../lib/types";

type Row = Record<string, string | number | boolean | null>;
interface Detail {
  document: StoDocument | null;
  items: StoItem[];
  deliveries: Row[];
  movements: Row[];
  billing: Row[];
  history: Row[];
  schedules: Row[];
  exceptions: Case[];
}

const STATE_CLS: Record<string, string> = {
  done: "bg-success text-[hsl(var(--background))] border-success",
  partial: "bg-warning text-[hsl(var(--background))] border-warning",
  current: "bg-primary text-[hsl(var(--background))] border-primary",
  pending: "bg-card text-muted-foreground border-border",
  skipped: "bg-muted text-muted-foreground border-border",
};

function Timeline({ stages }: { stages: Stage[] }) {
  return (
    <ol className="grid grid-cols-7 gap-1" data-testid="timeline">
      {stages.map((s, i) => (
        <li key={s.stage} className="relative min-w-0">
          {i < stages.length - 1 && <div className={cx("absolute left-1/2 top-3.5 h-0.5 w-full", s.state === "done" || s.state === "partial" ? "bg-success/60" : "bg-border")} />}
          <motion.div initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ delay: i * 0.07, type: "spring", stiffness: 500, damping: 30 }}
            className={cx("relative mx-auto grid h-7 w-7 place-items-center rounded-full border-2", STATE_CLS[s.state])}
            title={s.state}>
            {s.state === "done" ? <Check size={13} /> : s.state === "current" ? <Truck size={13} /> : s.state === "skipped" ? <X size={12} /> : s.state === "partial" ? <CircleDashed size={13} /> : <span className="text-[10px]">{i + 1}</span>}
          </motion.div>
          <div className="mt-1.5 text-center">
            <div className="text-[length:var(--text-ui-xs)] font-bold">{s.stage}</div>
            <div className="mono text-[10.5px] text-muted-foreground">{s.date ? day(s.date) : ""}</div>
            <div className="text-[10.5px] leading-tight text-muted-foreground">{s.detail}</div>
          </div>
          {s.events.length > 0 && (
            <ul className="mt-1.5 space-y-0.5">
              {s.events.map((e) => (
                <li key={e.ref + e.label + e.date} className={cx("rounded border px-1 py-0.5 text-[10px] leading-tight",
                  e.reversal ? "border-destructive/40 bg-destructive/10" : e.reversed ? "border-border bg-muted line-through opacity-70" : "border-border bg-background")}
                  title={e.ref}>
                  <span className="mono">{day(e.date)}</span> {e.label} <span className="mono font-bold">{e.qty > 0 ? "+" : ""}{qty(e.qty)}</span>
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ol>
  );
}

function Bridge({ it }: { it: StoItem }) {
  const req = num(it.requested_qty) || num(it.ordered_qty) || 1;
  const parts = [
    { k: "Received", v: num(it.received_qty), c: "bg-success" },
    { k: "In transit", v: num(it.in_transit_qty), c: "bg-primary" },
    { k: "Awaiting", v: num(it.awaiting_shipment_qty), c: "bg-warning" },
    { k: "Closed short", v: num(it.closed_short_qty), c: "bg-muted-foreground" },
  ];
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-muted">
        {parts.map((p) => p.v > 0 && <motion.div key={p.k} className={p.c} initial={{ width: 0 }} animate={{ width: `${(p.v / req) * 100}%` }} transition={{ duration: 0.6 }} title={`${p.k} ${p.v}`} />)}
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3 text-[length:var(--text-ui-xs)] text-muted-foreground">
        {parts.map((p) => <span key={p.k}><span className={cx("mr-1 inline-block h-2 w-2 rounded-full", p.c)} />{p.k} {qty(p.v)}</span>)}
        <span className={it.balance_ok ? "text-success" : "text-destructive"}>{it.balance_ok ? "balance ✓" : "balance ✗"}</span>
      </div>
    </div>
  );
}

const TABS = ["Material documents", "Deliveries", "PO history (EKBE)", "Schedule lines", "Intercompany billing"] as const;

export default function StoDetail() {
  const { ebeln } = useParams();
  const { data, loading, error, reload } = useApi<Detail>(`/api/stos/${ebeln}`);
  const [tab, setTab] = useState<(typeof TABS)[number]>("Material documents");
  const d = data?.data;
  const restricted = !!data?.values_restricted;
  if (error) return <div className="space-y-3"><Link to="/stos" className="inline-flex items-center gap-1 text-primary"><ArrowLeft size={14} /> STO explorer</Link><ErrorBanner error={error} onRetry={reload} /></div>;
  if (loading && !d) return <Skeleton rows={8} />;
  if (!d) return null;
  const doc = d.document;
  const first = d.items[0];
  return (
    <div className="space-y-4">
      <Link to="/stos" className="inline-flex items-center gap-1 text-[length:var(--text-ui-sm)] text-primary hover:underline"><ArrowLeft size={14} /> STO explorer</Link>
      <PageHeader title={`STO ${ebeln}`} source={data?.source} note={data?.note} restricted={restricted}
        subtitle={<>{first?.document_type} · {first?.transfer_type} · <span className="mono">{first?.supplying_plant} {first?.supplying_plant_name}</span> → <span className="mono">{first?.receiving_plant} {first?.receiving_plant_name}</span></>} />
      {doc && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8" data-testid="sto-header">
          {[
            ["Document status", <Badge key="s">{doc.document_status}</Badge>],
            ["Created", <span key="c" className="mono">{day(doc.created_on)}</span>],
            ["Ordering company", <span key="o" className="mono">{doc.ordering_company_code}</span>],
            ["Supplying → receiving CC", <span key="cc" className="mono">{first?.supplying_company_code} → {first?.receiving_company_code}</span>],
            ["Currency", <span key="cu" className="mono">{doc.document_currency}</span>],
            ["Items · open", `${doc.item_count} · ${doc.open_item_count}`],
            ["Deliveries", doc.delivery_count],
            ["Outstanding", restricted ? "restricted" : usd(doc.outstanding_value_usd)],
          ].map(([k, v]) => (
            <div key={String(k)} className="rounded-lg border border-border bg-card p-3">
              <div className="text-[length:var(--text-ui-xs)] uppercase tracking-wide text-muted-foreground">{k}</div>
              <div className="mt-1 text-[length:var(--text-ui-base)] font-bold">{v}</div>
            </div>
          ))}
        </div>
      )}
      {d.exceptions.length > 0 && (
        <Card title={<span className="flex items-center gap-2"><ShieldAlert size={15} className="text-warning" />Exceptions on this STO</span>}>
          <ul className="space-y-1.5">
            {d.exceptions.map((c) => (
              <li key={c.case_id} className="flex flex-wrap items-center gap-2 text-[length:var(--text-ui-sm)]">
                <PriorityBadge p={c.priority} /><Link className="mono text-primary hover:underline" to={`/exceptions?case=${c.case_id}`}>{c.case_ref}</Link>
                <span>item {c.sto_item}</span><span className="text-muted-foreground">{c.root_cause}</span><Badge>{c.status}</Badge>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {d.items.map((it) => (
        <Card key={it.sto_item_key} testId={`item-${it.sto_item}`}
          title={<span className="flex flex-wrap items-center gap-2">Item {it.sto_item} · <span className="mono">{it.material}</span> <span className="font-normal text-muted-foreground">{it.material_description}</span></span>}
          actions={<><Badge>{it.lifecycle_status}</Badge><span className="text-[length:var(--text-ui-xs)] text-muted-foreground">{it.division}</span></>}>
          <div className="mb-3 grid grid-cols-3 gap-2 text-[length:var(--text-ui-sm)] md:grid-cols-6 xl:grid-cols-11">
            {[
              ["Ordered", it.ordered_qty], ["Requested", it.requested_qty], ["Confirmed", it.confirmed_qty], ["In delivery", it.delivery_qty],
              ["Dispatched", it.shipped_qty], ["Received", it.received_qty], ["In transit", it.in_transit_qty], ["Awaiting", it.awaiting_shipment_qty],
              ["Outstanding", it.outstanding_transfer_qty], ["Billed", it.transfer_type === "Intercompany" ? it.billed_qty : null], ["Age (d)", it.in_transit_qty > 0 ? it.in_transit_age_days : null],
            ].map(([k, v]) => (
              <div key={String(k)} className="rounded-md bg-muted/60 px-2 py-1.5">
                <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{k}</div>
                <div className="mono font-bold">{v === null ? "–" : qty(v)}</div>
              </div>
            ))}
          </div>
          <Bridge it={it} />
          {!restricted && (
            <div className="mt-2 text-[length:var(--text-ui-xs)] text-muted-foreground">
              Unit price {money(it.unit_price_doc, it.document_currency)} · requested {money(it.ordered_value_doc, it.document_currency)} ({usd(it.ordered_value_usd)}) ·
              in transit {usd(it.in_transit_value_usd)} · awaiting {usd(it.awaiting_value_usd)}{it.transfer_type === "Intercompany" ? ` · billed ${money(it.billed_value_doc, it.document_currency)}` : ""}
            </div>
          )}
          <div className="mt-4 overflow-x-auto pb-1"><div className="min-w-[860px]">{it.timeline && <Timeline stages={it.timeline} />}</div></div>
        </Card>
      ))}
      <Card>
        <div role="tablist" className="mb-3 flex flex-wrap gap-1">
          {TABS.map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
              className={cx("rounded-md px-3 py-1.5 text-[length:var(--text-ui-sm)] font-semibold", tab === t ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted")}>{t}</button>
          ))}
        </div>
        <div className="overflow-x-auto">
          {tab === "Material documents" && (d.movements.length === 0 ? <Empty>No goods movements posted.</Empty> : (
            <table className="data w-full text-[length:var(--text-ui-sm)]" data-testid="movements">
              <thead><tr><th>Material doc</th><th>Item</th><th>Type</th><th>Class</th><th>Posted</th><th>Plant</th><th>Batch</th><th>Delivery</th><th className="num">Qty</th><th className="num">Signed</th><th>Reversal link</th><th className="num">Landed</th></tr></thead>
              <tbody>
                {d.movements.map((m) => (
                  <tr key={String(m.movement_key)} className={m.is_reversal ? "bg-destructive/5" : m.is_reversed ? "opacity-60" : ""}>
                    <td className="mono">{m.material_document}/{m.doc_line}</td><td className="mono">{m.sto_item}</td>
                    <td><span className="mono">{m.movement_type}</span> <span className="text-muted-foreground">{m.movement_name}</span></td>
                    <td>{m.movement_class}</td><td className="mono">{day(m.posting_date)}</td><td className="mono">{m.plant}</td><td className="mono">{m.batch}</td>
                    <td className="mono">{m.delivery ?? "–"}</td><td className="num">{qty(m.quantity)}</td><td className="num font-bold">{num(m.signed_qty) > 0 ? "+" : ""}{qty(m.signed_qty)}</td>
                    <td className="text-[length:var(--text-ui-xs)]">
                      {m.is_reversal ? <span className="inline-flex items-center gap-1 text-destructive"><Repeat2 size={12} />reverses {String(m.reverses_movement_key)}</span>
                        : m.is_reversed ? <span className="inline-flex items-center gap-1"><CornerDownRight size={12} />reversed by {String(m.reversed_by_movement_key)}</span>
                        : m.is_auto_line ? "system line (XAUTO)" : "–"}
                    </td>
                    <td className={cx("num", num(m.landed_copies) > 1 && "font-bold text-warning")} title={num(m.landed_copies) > 1 ? "Landed more than once in bronze; counted once" : ""}>{m.landed_copies}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
          {tab === "Deliveries" && (d.deliveries.length === 0 ? <Empty>No deliveries created.</Empty> : (
            <table className="data w-full text-[length:var(--text-ui-sm)]" data-testid="deliveries">
              <thead><tr><th>Delivery</th><th>Item</th><th>Type</th><th>STO item</th><th>Batch</th><th className="num">LFIMG</th><th className="num">Counted</th><th>Batch split</th><th>Created</th><th>Planned GI</th><th>Actual GI</th><th>GM status</th><th>Mode</th><th>BOL / AWB</th></tr></thead>
              <tbody>
                {d.deliveries.map((x) => (
                  <tr key={`${x.delivery}-${x.delivery_item}`} className={x.is_batch_split_main ? "opacity-60" : ""}>
                    <td className="mono">{x.delivery}</td><td className="mono">{x.delivery_item}</td><td>{x.delivery_type}</td><td className="mono">{x.sto_item}</td><td className="mono">{x.batch || "–"}</td>
                    <td className="num">{qty(x.delivery_qty_raw)}</td><td className="num font-bold">{qty(x.counted_delivery_qty)}</td>
                    <td className="text-[length:var(--text-ui-xs)]">{x.is_batch_split_main ? "main item (not counted)" : x.is_batch_split_sub ? `sub of ${x.higher_level_item}` : "–"}</td>
                    <td className="mono">{day(x.created_on)}</td><td className="mono">{day(x.planned_gi_date)}</td><td className="mono">{day(x.actual_gi_date)}</td>
                    <td>{x.goods_movement_status === "C" ? "C · posted" : x.goods_movement_status === "A" ? "A · not yet" : x.goods_movement_status}</td><td>{x.transport_type}</td><td className="mono">{x.bill_of_lading || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
          {tab === "PO history (EKBE)" && (d.history.length === 0 ? <Empty>No PO history.</Empty> : (
            <table className="data w-full text-[length:var(--text-ui-sm)]">
              <thead><tr><th>Event</th><th>Category</th><th>Material doc</th><th>Item</th><th>Movement</th><th>Posted</th><th>Delivery</th><th>Plant</th><th className="num">Qty</th><th className="num">Signed</th></tr></thead>
              <tbody>
                {d.history.map((h) => (
                  <tr key={String(h.history_key)}><td>{h.event_type === "1" ? "1 · goods receipt" : "6 · goods issue"}</td><td>{h.history_category}</td><td className="mono">{h.material_document}/{h.doc_line}</td>
                    <td className="mono">{h.sto_item}</td><td className="mono">{h.movement_type}</td><td className="mono">{day(h.posting_date)}</td><td className="mono">{h.delivery ?? "–"}</td><td className="mono">{h.plant}</td>
                    <td className="num">{qty(h.quantity)}</td><td className="num font-bold">{qty(h.signed_qty)}</td></tr>
                ))}
              </tbody>
            </table>
          ))}
          {tab === "Schedule lines" && (
            <table className="data w-full text-[length:var(--text-ui-sm)]">
              <thead><tr><th>Item</th><th>Line</th><th>Delivery date</th><th className="num">Scheduled</th><th className="num">Confirmed (MNG02)</th><th className="num">SAP issued (WAMNG)</th><th className="num">SAP received (WEMNG)</th></tr></thead>
              <tbody>
                {d.schedules.map((s) => (
                  <tr key={`${s.sto_item}-${s.schedule_line}`}><td className="mono">{s.sto_item}</td><td className="mono">{s.schedule_line}</td><td className="mono">{day(s.delivery_date)}</td>
                    <td className="num">{qty(s.scheduled_qty)}</td><td className="num">{qty(s.confirmed_qty)}</td><td className="num">{qty(s.sap_issued_qty)}</td><td className="num">{qty(s.sap_received_qty)}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {tab === "Intercompany billing" && (d.billing.length === 0 ? <Empty>{first?.transfer_type === "Intercompany" ? "No intercompany invoice yet." : "Intracompany transfer: no intercompany billing."}</Empty> : (
            <table className="data w-full text-[length:var(--text-ui-sm)]">
              <thead><tr><th>Billing doc</th><th>Item</th><th>Type</th><th>Date</th><th>STO item</th><th>Delivery</th><th className="num">Billed qty</th>{!restricted && <th className="num">Net value</th>}{!restricted && <th className="num">USD</th>}<th>Effect</th></tr></thead>
              <tbody>
                {d.billing.map((b) => (
                  <tr key={`${b.billing_document}-${b.billing_item}`} className={b.is_effective ? "" : "opacity-60"}>
                    <td className="mono">{b.billing_document}</td><td className="mono">{b.billing_item}</td><td>{b.billing_type}</td><td className="mono">{day(b.billing_date)}</td>
                    <td className="mono">{b.sto_item}</td><td className="mono">{b.delivery}</td><td className="num">{qty(b.billed_qty)}</td>
                    {!restricted && <td className="num">{money(b.net_value_doc, String(b.document_currency))}</td>}{!restricted && <td className="num">{usd(b.net_value_usd)}</td>}
                    <td className="text-[length:var(--text-ui-xs)]">{b.is_effective ? "counted" : b.is_cancelled ? "cancelled original (not counted)" : "cancellation document (not counted)"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
        </div>
      </Card>
    </div>
  );
}
