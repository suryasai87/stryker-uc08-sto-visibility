import { ArrowRight, PackageCheck, PackageOpen, ShieldAlert, Timer, Truck, Warehouse } from "lucide-react";
import { Link } from "react-router-dom";
import { Bar as RBar, BarChart, CartesianGrid, Cell, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Bar, Card, ErrorBanner, Kpi, PageHeader, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import { num, qty, usd } from "../lib/format";

type Agg = Record<string, number | null> & { items: number };
interface OverviewData {
  as_of_date: string | null;
  totals: Agg & { sto_count: number; open_sto_count: number; item_count: number; open_item_count: number };
  by_division: (Agg & { division: string })[];
  by_transfer_type: (Agg & { transfer_type: string })[];
  by_status: { status: string; items: number; requested_qty: number; ordered_value_usd: number | null }[];
  ageing: { bucket: string; items: number; in_transit_qty: number; in_transit_value_usd: number }[];
  top_lanes: (Agg & { lane: string; transfer_type: string })[];
  open_exceptions: { count: number; p1: number; by_rule: Record<string, number> };
}

const tip = { contentStyle: { background: "hsl(var(--card))", border: "1px solid hsl(var(--border))", borderRadius: 8, fontSize: 12 }, labelStyle: { color: "hsl(var(--foreground))" } };
const axis = { stroke: "hsl(var(--muted-foreground))", fontSize: 11 };
const STATUS_COLORS: Record<string, string> = {
  Created: "hsl(var(--muted-foreground))", Confirmed: "hsl(var(--info))", "Delivery created": "hsl(var(--violet))", "Partially shipped": "hsl(var(--warning))",
  "Fully shipped / in transit": "hsl(var(--primary))", "Partially received": "hsl(var(--db-teal))", Completed: "hsl(var(--success))",
  "Administratively closed": "hsl(var(--border))", Cancelled: "hsl(var(--destructive))",
};

export default function Overview() {
  const { data, loading, error, reload } = useApi<OverviewData>("/api/overview");
  const d = data?.data;
  const restricted = !!data?.values_restricted;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  const t = d?.totals;
  return (
    <div className="space-y-5">
      <PageHeader title="STO position overview" source={data?.source} note={data?.note} restricted={restricted}
        subtitle={<>What has been requested, dispatched, received, what is in transit and what still awaits shipment, across every division and plant lane{d?.as_of_date ? <> · as of <span className="mono">{d.as_of_date}</span></> : null}.</>} />
      {loading && !d ? <Skeleton rows={6} /> : t && d && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-7" data-testid="kpis">
            <Kpi testId="kpi-requested" label="Requested" value={qty(t.requested_qty)} sub={restricted ? `${t.sto_count} STOs · ${t.item_count} items` : `${usd(t.ordered_value_usd, true)} · ${t.sto_count} STOs`} icon={<PackageOpen size={15} />} />
            <Kpi testId="kpi-confirmed" label="Confirmed" value={qty(t.confirmed_qty)} sub="ATP-committed" tone="info" />
            <Kpi testId="kpi-dispatched" label="Dispatched" value={qty(t.shipped_qty)} sub={restricted ? "goods issue, net" : usd(t.shipped_value_usd, true)} tone="primary" icon={<Truck size={15} />} />
            <Kpi testId="kpi-in-transit" label="In transit" value={qty(t.in_transit_qty)} sub={restricted ? "dispatched − received" : usd(t.in_transit_value_usd, true)} tone="primary" icon={<Timer size={15} />} />
            <Kpi testId="kpi-received" label="Received" value={qty(t.received_qty)} sub={restricted ? "goods receipt, net" : usd(t.received_value_usd, true)} tone="success" icon={<PackageCheck size={15} />} />
            <Kpi testId="kpi-awaiting" label="Awaiting shipment" value={qty(t.awaiting_shipment_qty)} sub={restricted ? "open requirement" : usd(t.awaiting_value_usd, true)} tone="warning" icon={<Warehouse size={15} />} />
            <Kpi testId="kpi-exceptions" label="Open exceptions" value={d.open_exceptions.count} sub={`${d.open_exceptions.p1} P1 · ${t.open_sto_count} open STOs`} tone={d.open_exceptions.p1 ? "danger" : "default"} icon={<ShieldAlert size={15} />} />
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="By division (quantity)" className="xl:col-span-2" testId="by-division">
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={d.by_division} margin={{ left: 8, right: 8, top: 8 }}>
                    <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="division" {...axis} />
                    <YAxis {...axis} />
                    <Tooltip {...tip} cursor={{ fill: "hsl(var(--muted) / .4)" }} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <RBar dataKey="received_qty" name="Received" stackId="a" fill="hsl(var(--success))" />
                    <RBar dataKey="in_transit_qty" name="In transit" stackId="a" fill="hsl(var(--primary))" />
                    <RBar dataKey="awaiting_shipment_qty" name="Awaiting shipment" stackId="a" fill="hsl(var(--warning))" />
                    <RBar dataKey="closed_short_qty" name="Closed short" stackId="a" fill="hsl(var(--muted-foreground))" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="In-transit ageing" testId="ageing">
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={d.ageing} margin={{ left: 8, right: 8, top: 8 }}>
                    <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="bucket" {...axis} />
                    <YAxis {...axis} />
                    <Tooltip {...tip} cursor={{ fill: "hsl(var(--muted) / .4)" }} />
                    <RBar dataKey="in_transit_qty" name="Units in transit" radius={[4, 4, 0, 0]}>
                      {d.ageing.map((a) => <Cell key={a.bucket} fill={a.bucket === ">30 days" ? "hsl(var(--destructive))" : a.bucket === "15-30 days" ? "hsl(var(--warning))" : "hsl(var(--primary))"} />)}
                    </RBar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="Lifecycle status (items)" testId="by-status">
              <div className="space-y-2">
                {d.by_status.map((s) => (
                  <Link key={s.status} to={`/stos?status=${encodeURIComponent(s.status)}`} className="block rounded-md px-1 py-0.5 hover:bg-muted">
                    <div className="flex justify-between text-[length:var(--text-ui-sm)]"><span className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: STATUS_COLORS[s.status] }} />{s.status}</span><span className="mono">{s.items}</span></div>
                  </Link>
                ))}
              </div>
            </Card>
            <Card title="Intracompany vs intercompany" testId="by-type">
              <div className="overflow-x-auto"><table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>Type</th><th className="num">Items</th><th className="num">In transit</th><th className="num">Awaiting</th>{!restricted && <th className="num">USD out.</th>}</tr></thead>
                <tbody>
                  {d.by_transfer_type.map((r) => (
                    <tr key={r.transfer_type}><td>{r.transfer_type}</td><td className="num">{r.items}</td><td className="num">{qty(r.in_transit_qty)}</td><td className="num">{qty(r.awaiting_shipment_qty)}</td>{!restricted && <td className="num">{usd(r.outstanding_value_usd, true)}</td>}</tr>
                  ))}
                </tbody>
              </table></div>
              <div className="mt-4 space-y-2">
                {d.by_division.map((r) => (
                  <div key={r.division}>
                    <div className="flex justify-between text-[length:var(--text-ui-xs)] text-muted-foreground"><span>{r.division}: received of requested</span><span className="mono">{qty(r.received_qty)} / {qty(r.requested_qty)}</span></div>
                    <Bar value={num(r.received_qty)} max={num(r.requested_qty)} tone="success" />
                  </div>
                ))}
              </div>
            </Card>
            <Card title="Top lanes by outstanding" testId="top-lanes" actions={<Link to="/lanes" className="inline-flex items-center gap-1 text-[length:var(--text-ui-xs)] text-primary hover:underline">Lanes <ArrowRight size={12} /></Link>}>
              <table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>Lane</th><th className="num">In transit</th><th className="num">Awaiting</th>{!restricted && <th className="num">USD</th>}</tr></thead>
                <tbody>
                  {d.top_lanes.map((l) => (
                    <tr key={l.lane}><td className="mono">{l.lane}<div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{l.transfer_type}</div></td><td className="num">{qty(l.in_transit_qty)}</td><td className="num">{qty(l.awaiting_shipment_qty)}</td>{!restricted && <td className="num">{usd(l.outstanding_value_usd, true)}</td>}</tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
