import { Link } from "react-router-dom";
import { useState } from "react";
import { Bar as RBar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Bar, Card, Empty, ErrorBanner, Kpi, PageHeader, Select, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import { day, qty, usd } from "../lib/format";
import type { StoItem } from "../lib/types";

interface Payload {
  items: StoItem[];
  buckets: { bucket: string; items: number; qty: number; value_usd: number; intracompany: number; intercompany: number }[];
  totals: { in_transit_qty: number; in_transit_value_usd: number | null };
  thresholds: Record<string, number>;
}

const tip = { contentStyle: { background: "hsl(var(--card))", border: "1px solid hsl(var(--border))", borderRadius: 8, fontSize: 12 } };
const axis = { stroke: "hsl(var(--muted-foreground))", fontSize: 11 };

export default function InTransit() {
  const [minAge, setMinAge] = useState("0");
  const [type, setType] = useState("");
  const { data, loading, error, reload } = useApi<Payload>(`/api/in-transit?min_age=${minAge}${type ? `&transfer_type=${type}` : ""}`);
  const d = data?.data;
  const restricted = !!data?.values_restricted;
  const intra = d?.thresholds?.["IN_TRANSIT_OVERDUE.intra_days"] ?? 10;
  const inter = d?.thresholds?.["IN_TRANSIT_OVERDUE.inter_days"] ?? 30;
  const overdue = (d?.items ?? []).filter((i) => i.in_transit_age_days > (i.transfer_type === "Intercompany" ? inter : intra));
  return (
    <div className="space-y-4">
      <PageHeader title="In-transit monitor" source={data?.source} note={data?.note} restricted={restricted}
        subtitle={<>Stock that has left the supplying plant (goods issue) and is not yet received, aged FIFO from the oldest unreceived goods issue. Lane standard: intracompany {intra} days, intercompany {inter} days (editable by admins).</>} />
      {error && <ErrorBanner error={error} onRetry={reload} />}
      <div className="flex flex-wrap items-end gap-3">
        <Select name="min_age" label="Minimum age" value={minAge} onChange={setMinAge} options={["0", "7", "14", "30"]} allLabel={null} />
        <Select name="transfer_type" label="Transfer type" value={type} onChange={setType} options={["Intracompany", "Intercompany"]} />
      </div>
      {loading && !d ? <Skeleton rows={6} /> : d && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Kpi label="Items in transit" value={d.items.length} />
            <Kpi label="Units in transit" value={qty(d.totals.in_transit_qty)} tone="primary" />
            <Kpi label="Value in transit" value={restricted ? "restricted" : usd(d.totals.in_transit_value_usd, true)} tone="primary" />
            <Kpi label="Beyond lane standard" value={overdue.length} tone={overdue.length ? "danger" : "success"} sub="raise IN_TRANSIT_OVERDUE" />
          </div>
          <Card title="Ageing buckets">
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={d.buckets}>
                  <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="bucket" {...axis} /><YAxis {...axis} allowDecimals={false} />
                  <Tooltip {...tip} cursor={{ fill: "hsl(var(--muted) / .4)" }} /><Legend wrapperStyle={{ fontSize: 12 }} />
                  <RBar dataKey="intracompany" name="Intracompany items" stackId="a" fill="hsl(var(--primary))" />
                  <RBar dataKey="intercompany" name="Intercompany items" stackId="a" fill="hsl(var(--db-orange))" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
          <Card title="Stock in transit, oldest first">
            {d.items.length === 0 ? <Empty>Nothing in transit at this age.</Empty> : (
              <div className="overflow-x-auto">
                <table className="data w-full text-[length:var(--text-ui-sm)]" data-testid="in-transit-table">
                  <thead><tr><th>STO / item</th><th>Lane</th><th>Type</th><th>Material</th><th>Status</th><th>Since</th><th className="w-48">Age vs standard</th><th className="num">Dispatched</th><th className="num">Received</th><th className="num">In transit</th>{!restricted && <th className="num">Value USD</th>}<th>Deliveries</th></tr></thead>
                  <tbody>
                    {d.items.map((i) => {
                      const lim = i.transfer_type === "Intercompany" ? inter : intra;
                      const over = i.in_transit_age_days > lim;
                      return (
                        <tr key={i.sto_item_key}>
                          <td className="mono"><Link className="text-primary hover:underline" to={`/stos/${i.sto_number}`}>{i.sto_number}</Link>/{i.sto_item}</td>
                          <td className="mono">{i.lane}</td><td>{i.transfer_type}</td>
                          <td><span className="mono">{i.material}</span><div className="max-w-[200px] truncate text-[length:var(--text-ui-xs)] text-muted-foreground">{i.material_description}</div></td>
                          <td><Badge>{i.lifecycle_status}</Badge></td><td className="mono">{day(i.in_transit_since)}</td>
                          <td><div className="flex items-center gap-2"><span className={`mono w-10 text-right font-bold ${over ? "text-destructive" : ""}`}>{i.in_transit_age_days}d</span><Bar value={i.in_transit_age_days} max={Math.max(lim * 2, i.in_transit_age_days)} tone={over ? "danger" : i.in_transit_age_days > lim * 0.7 ? "warning" : "success"} /></div></td>
                          <td className="num">{qty(i.shipped_qty)}</td><td className="num">{qty(i.received_qty)}</td><td className="num font-bold text-primary">{qty(i.in_transit_qty)}</td>
                          {!restricted && <td className="num">{usd(i.in_transit_value_usd)}</td>}
                          <td className="mono text-[length:var(--text-ui-xs)]">{i.delivery_list ?? "–"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
