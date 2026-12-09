import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Badge, Card, Empty, ErrorBanner, Field, inputCls, PageHeader, Select, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import { day, qty, usd } from "../lib/format";
import type { StoDocument, StoItem } from "../lib/types";

interface Payload {
  items: StoItem[];
  documents: StoDocument[];
  facets: Record<string, string[]>;
  total_items: number;
  as_of_date: string | null;
}

const KEYS = ["status", "transfer_type", "supplying_plant", "receiving_plant", "division", "material", "q", "open_only"] as const;

export default function StoExplorer() {
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const [view, setView] = useState<"items" | "documents">("items");
  const query = useMemo(() => {
    const p = new URLSearchParams();
    for (const k of KEYS) {
      const v = params.get(k);
      if (v) p.set(k, v);
    }
    return p.toString();
  }, [params]);
  const { data, loading, error, reload } = useApi<Payload>(`/api/stos${query ? `?${query}` : ""}`);
  const d = data?.data;
  const restricted = !!data?.values_restricted;
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    if (v) p.set(k, v);
    else p.delete(k);
    setParams(p, { replace: true });
  };
  const f = d?.facets ?? {};
  return (
    <div className="space-y-4">
      <PageHeader title="STO explorer" source={data?.source} note={data?.note} restricted={restricted}
        subtitle="Every stock transfer order at document and item grain. Filter by lifecycle status, transfer type, plant, division or material; open an STO for its lifecycle and the deliveries and material documents behind each number." />
      <Card>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
          <Select name="status" label="Status" value={params.get("status") ?? ""} onChange={(v) => set("status", v)} options={f.status ?? []} />
          <Select name="transfer_type" label="Transfer type" value={params.get("transfer_type") ?? ""} onChange={(v) => set("transfer_type", v)} options={f.transfer_type ?? []} />
          <Select name="supplying_plant" label="Supplying plant" value={params.get("supplying_plant") ?? ""} onChange={(v) => set("supplying_plant", v)} options={f.supplying_plant ?? []} />
          <Select name="receiving_plant" label="Receiving plant" value={params.get("receiving_plant") ?? ""} onChange={(v) => set("receiving_plant", v)} options={f.receiving_plant ?? []} />
          <Select name="division" label="Division" value={params.get("division") ?? ""} onChange={(v) => set("division", v)} options={f.division ?? []} />
          <Select name="material" label="Material" value={params.get("material") ?? ""} onChange={(v) => set("material", v)} options={f.material ?? []} />
          <Field label="Search">
            <div className="relative">
              <Search size={13} className="absolute left-2 top-2.5 text-muted-foreground" />
              <input name="q" aria-label="Search STOs" className={`${inputCls} w-full pl-7`} placeholder="STO, material, delivery…" defaultValue={params.get("q") ?? ""}
                onKeyDown={(e) => { if (e.key === "Enter") set("q", (e.target as HTMLInputElement).value); }} onBlur={(e) => set("q", e.target.value)} />
            </div>
          </Field>
          <Field label="Scope">
            <select name="open_only" aria-label="Scope" className={inputCls} value={params.get("open_only") ?? ""} onChange={(e) => set("open_only", e.target.value)}>
              <option value="">All items</option>
              <option value="true">Open only</option>
            </select>
          </Field>
        </div>
      </Card>
      {error && <ErrorBanner error={error} onRetry={reload} />}
      <Card title={d ? `${view === "items" ? `${d.items.length} items` : `${d.documents.length} STOs`} (of ${d.total_items} items)` : "Loading"}
        actions={
          <div role="radiogroup" aria-label="Grain" className="inline-flex rounded-lg border border-border bg-muted p-0.5 text-[length:var(--text-ui-sm)]">
            {(["items", "documents"] as const).map((v) => (
              <button key={v} role="radio" aria-checked={view === v} onClick={() => setView(v)} data-testid={`grain-${v}`}
                className={`rounded-md px-3 py-1 font-semibold ${view === v ? "bg-primary text-primary-foreground" : "text-muted-foreground"}`}>
                {v === "items" ? "STO item" : "STO document"}
              </button>
            ))}
          </div>
        }>
        {loading && !d ? <Skeleton rows={8} /> : !d || (view === "items" ? d.items : d.documents).length === 0 ? <Empty>No STOs match these filters.</Empty> : view === "items" ? (
          <div className="overflow-x-auto">
            <table className="data w-full text-[length:var(--text-ui-sm)]" data-testid="sto-table">
              <thead>
                <tr><th>STO / item</th><th>Type</th><th>Lane</th><th>Material</th><th>Division</th><th>Status</th>
                  <th className="num">Requested</th><th className="num">Confirmed</th><th className="num">Dispatched</th><th className="num">Received</th>
                  <th className="num">In transit</th><th className="num">Awaiting</th><th className="num">Age (d)</th>{!restricted && <th className="num">Outstanding USD</th>}</tr>
              </thead>
              <tbody>
                {d.items.map((i) => (
                  <tr key={i.sto_item_key} className="cursor-pointer" onClick={() => nav(`/stos/${i.sto_number}`)} data-testid={`sto-row-${i.sto_item_key}`}>
                    <td className="mono"><Link to={`/stos/${i.sto_number}`} className="text-primary hover:underline" onClick={(e) => e.stopPropagation()}>{i.sto_number}</Link>/{i.sto_item}</td>
                    <td><span title={i.document_type}>{i.transfer_type === "Intracompany" ? "Intra" : "Inter"}</span> <span className="text-muted-foreground">{i.document_type}</span></td>
                    <td className="mono">{i.lane}</td>
                    <td><div className="mono">{i.material}</div><div className="max-w-[220px] truncate text-[length:var(--text-ui-xs)] text-muted-foreground">{i.material_description}</div></td>
                    <td>{i.division}</td>
                    <td><Badge>{i.lifecycle_status}</Badge></td>
                    <td className="num">{qty(i.requested_qty)}</td><td className="num">{qty(i.confirmed_qty)}</td><td className="num">{qty(i.shipped_qty)}</td>
                    <td className="num">{qty(i.received_qty)}</td><td className="num font-bold text-primary">{qty(i.in_transit_qty)}</td>
                    <td className="num text-warning">{qty(i.awaiting_shipment_qty)}</td>
                    <td className={`num ${i.in_transit_age_days > 30 ? "text-destructive font-bold" : ""}`}>{i.in_transit_qty > 0 ? i.in_transit_age_days : "–"}</td>
                    {!restricted && <td className="num">{usd(i.outstanding_value_usd)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="data w-full text-[length:var(--text-ui-sm)]" data-testid="doc-table">
              <thead>
                <tr><th>STO</th><th>Type</th><th>Lane</th><th>Divisions</th><th>Created</th><th>Status</th><th className="num">Items</th><th className="num">Open</th>
                  <th className="num">Requested</th><th className="num">Dispatched</th><th className="num">Received</th><th className="num">In transit</th><th className="num">Awaiting</th>
                  <th className="num">Deliveries</th>{!restricted && <th className="num">Outstanding USD</th>}</tr>
              </thead>
              <tbody>
                {d.documents.map((x) => (
                  <tr key={x.sto_number} className="cursor-pointer" onClick={() => nav(`/stos/${x.sto_number}`)}>
                    <td className="mono text-primary">{x.sto_number}</td><td>{x.transfer_type} <span className="text-muted-foreground">{x.document_type}</span></td>
                    <td className="mono">{x.lane}</td><td>{x.divisions}</td><td className="mono">{day(x.created_on)}</td><td><Badge>{x.document_status}</Badge></td>
                    <td className="num">{x.item_count}</td><td className="num">{x.open_item_count}</td><td className="num">{qty(x.requested_qty)}</td>
                    <td className="num">{qty(x.shipped_qty)}</td><td className="num">{qty(x.received_qty)}</td><td className="num text-primary">{qty(x.in_transit_qty)}</td>
                    <td className="num text-warning">{qty(x.awaiting_shipment_qty)}</td><td className="num">{x.delivery_count}</td>
                    {!restricted && <td className="num">{usd(x.outstanding_value_usd)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
