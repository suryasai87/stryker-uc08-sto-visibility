import { motion } from "framer-motion";
import { useMemo, useState } from "react";
import { Card, cx, ErrorBanner, PageHeader, Select, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import { num, qty, usd } from "../lib/format";

interface Lane {
  lane: string; supplying_plant: string; supplying_plant_name: string; receiving_plant: string; receiving_plant_name: string; transfer_type: string;
  supplying_lat: number; supplying_lon: number; receiving_lat: number; receiving_lon: number; sto_count: number; item_count: number; open_item_count: number;
  requested_qty: number; shipped_qty: number; received_qty: number; in_transit_qty: number; awaiting_shipment_qty: number;
  ordered_value_usd: number | null; in_transit_value_usd: number | null; awaiting_value_usd: number | null; max_in_transit_age_days: number; divisions: string;
}
interface Plant { plant: string; plant_name: string; city: string; country: string; company_code: string; latitude: number; longitude: number; plant_role: string; geo_region: string }
interface Payload { lanes: Lane[]; plants: Plant[]; supplying: string[]; receiving: string[]; matrix: { supplying_plant: string; cells: Record<string, Lane> }[] }

const MEASURES: Record<string, { label: string; get: (l: Lane) => number; fmt: (v: number) => string; value?: boolean }> = {
  in_transit_qty: { label: "In transit (units)", get: (l) => num(l.in_transit_qty), fmt: (v) => qty(v) },
  awaiting_shipment_qty: { label: "Awaiting shipment (units)", get: (l) => num(l.awaiting_shipment_qty), fmt: (v) => qty(v) },
  in_transit_value_usd: { label: "In-transit value (USD)", get: (l) => num(l.in_transit_value_usd), fmt: (v) => usd(v, true), value: true },
  awaiting_value_usd: { label: "Awaiting value (USD)", get: (l) => num(l.awaiting_value_usd), fmt: (v) => usd(v, true), value: true },
  sto_count: { label: "STOs", get: (l) => num(l.sto_count), fmt: (v) => qty(v) },
  max_in_transit_age_days: { label: "Oldest in transit (days)", get: (l) => num(l.max_in_transit_age_days), fmt: (v) => `${v}d` },
};

// Schematic map: each region gets its own panel and local projection (Europe's plants sit ~60 km apart, a global
// projection would stack them), then a small relaxation pushes points that are still too close apart.
const W = 1000, H = 430;
const REGIONS = [
  { name: "Americas", x0: 30, x1: 400, lon0: -126, lon1: -70, lat0: 46, lat1: 29 },
  { name: "Europe", x0: 455, x1: 775, lon0: -11, lon1: 13, lat0: 56.5, lat1: 49.5 },
  { name: "Asia-Pacific", x0: 835, x1: 975, lon0: 128, lon1: 146, lat0: 42, lat1: 30 },
];
const regionOf = (lon: number) => (lon < -30 ? 0 : lon < 60 ? 1 : 2);
function proj(lat: number, lon: number): [number, number] {
  const r = REGIONS[regionOf(lon)];
  const x = r.x0 + ((lon - r.lon0) / (r.lon1 - r.lon0)) * (r.x1 - r.x0);
  const y = 80 + ((r.lat0 - lat) / (r.lat0 - r.lat1)) * (H - 140);
  return [x, y];
}
function layoutPlants(plants: Plant[]): Record<string, [number, number]> {
  const pts = plants.filter((p) => p.latitude != null).map((p) => ({ id: p.plant, r: regionOf(p.longitude), xy: proj(p.latitude, p.longitude) }));
  const MIN = 74;
  for (let it = 0; it < 80; it++) {
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        const a = pts[i], b = pts[j];
        let dx = b.xy[0] - a.xy[0], dy = b.xy[1] - a.xy[1];
        let d = Math.hypot(dx, dy);
        if (d >= MIN) continue;
        if (d < 0.01) { dx = 0; dy = 1; d = 1; }
        const push = (MIN - d) / 2;
        a.xy = [a.xy[0] - (dx / d) * push, a.xy[1] - (dy / d) * push];
        b.xy = [b.xy[0] + (dx / d) * push, b.xy[1] + (dy / d) * push];
      }
    }
    for (const p of pts) {
      const r = REGIONS[p.r];
      p.xy = [Math.min(r.x1 - 10, Math.max(r.x0 + 10, p.xy[0])), Math.min(H - 40, Math.max(70, p.xy[1]))];
    }
  }
  return Object.fromEntries(pts.map((p) => [p.id, p.xy]));
}

function arc(a: [number, number], b: [number, number]): string {
  const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const lift = Math.min(160, Math.hypot(dx, dy) * 0.35) + 14;
  return `M ${a[0]} ${a[1]} Q ${mx - dy * 0.08} ${my - lift} ${b[0]} ${b[1]}`;
}

export default function Lanes() {
  const { data, loading, error, reload } = useApi<Payload>("/api/lanes");
  const restricted = !!data?.values_restricted;
  const [measure, setMeasure] = useState("in_transit_qty");
  const [hover, setHover] = useState<string | null>(null);
  const d = data?.data;
  const m = MEASURES[measure];
  const max = useMemo(() => Math.max(1, ...(d?.lanes ?? []).map((l) => m.get(l))), [d, m]);
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  const options = Object.keys(MEASURES).filter((k) => !(restricted && MEASURES[k].value));
  const plants = d?.plants ?? [];
  const pos = layoutPlants(plants);
  const at = (plant: string, lat: number, lon: number): [number, number] => pos[plant] ?? proj(lat, lon);
  return (
    <div className="space-y-4">
      <PageHeader title="Plant-to-plant lanes" source={data?.source} note={data?.note} restricted={restricted}
        subtitle="Supplying → receiving plant lanes across the global network. Arc width follows the selected measure; orange lanes are intercompany (cross-entity), blue intracompany." />
      <div className="flex items-end gap-3"><Select name="measure" label="Measure" value={measure} onChange={setMeasure} options={options} allLabel={null}
        labels={Object.fromEntries(Object.entries(MEASURES).map(([k, v]) => [k, v.label]))} /></div>
      {loading && !d ? <Skeleton rows={8} /> : d && (
        <>
          <Card title="Lane map" testId="lane-map">
            <div className="overflow-x-auto">
              <svg viewBox={`0 0 ${W} ${H}`} className="w-full min-w-[760px]" role="img" aria-label="Map of plant lanes">
                <defs>
                  <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M 40 0 L 0 0 0 40" fill="none" stroke="hsl(var(--border))" strokeWidth="0.6" /></pattern>
                </defs>
                <rect width={W} height={H} fill="url(#grid)" opacity="0.5" />
                {REGIONS.map((r) => (
                  <g key={r.name}>
                    <rect x={r.x0 - 18} y={34} width={r.x1 - r.x0 + 36} height={H - 52} rx={14} fill="hsl(var(--muted) / .25)" stroke="hsl(var(--border))" strokeDasharray="4 6" />
                    <text x={r.x0 - 6} y={54} fill="hsl(var(--muted-foreground))" fontSize="12" fontWeight="700" letterSpacing="1">{r.name.toUpperCase()}</text>
                  </g>
                ))}
                {d.lanes.map((l, i) => {
                  const a = at(l.supplying_plant, l.supplying_lat, l.supplying_lon), b = at(l.receiving_plant, l.receiving_lat, l.receiving_lon);
                  const v = m.get(l);
                  const w = 1.2 + (v / max) * 9;
                  const color = l.transfer_type === "Intercompany" ? "hsl(var(--db-orange))" : "hsl(var(--primary))";
                  const p = arc(a, b);
                  const active = hover === l.lane;
                  return (
                    <g key={l.lane} onMouseEnter={() => setHover(l.lane)} onMouseLeave={() => setHover(null)} style={{ cursor: "pointer" }}>
                      <path id={`lane-${i}`} d={p} fill="none" stroke={color} strokeOpacity={active ? 0.9 : v > 0 ? 0.45 : 0.15} strokeWidth={v > 0 ? w : 1} strokeLinecap="round" />
                      {v > 0 && (
                        <path d={p} fill="none" stroke={color} strokeWidth={Math.max(1.5, w / 2)} strokeDasharray="6 240" strokeLinecap="round" style={{ animation: "dash-flow 7s linear infinite" }} />
                      )}
                      {v > 0 && (
                        <circle r={3 + w / 3} fill={color}>
                          <animateMotion dur={`${3 + (i % 4) * 0.5}s`} repeatCount="indefinite"><mpath href={`#lane-${i}`} /></animateMotion>
                        </circle>
                      )}
                      <title>{`${l.lane} (${l.transfer_type})\n${m.label}: ${m.fmt(v)}\nSTOs ${l.sto_count} · in transit ${qty(l.in_transit_qty)} · awaiting ${qty(l.awaiting_shipment_qty)}`}</title>
                    </g>
                  );
                })}
                {plants.filter((p) => p.latitude != null).map((p) => {
                  const [x, y] = at(p.plant, p.latitude, p.longitude);
                  const dc = p.plant_role.startsWith("Distribution");
                  return (
                    <g key={p.plant}>
                      <motion.circle cx={x} cy={y} r={dc ? 7 : 5.5} initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ type: "spring", stiffness: 260, damping: 20 }}
                        fill={dc ? "hsl(var(--card))" : "hsl(var(--foreground))"} stroke="hsl(var(--foreground))" strokeWidth={2} />
                      <text x={x} y={y - 13} textAnchor="middle" fontSize="11.5" fontWeight="800" fill="hsl(var(--foreground))" paintOrder="stroke" stroke="hsl(var(--card))" strokeWidth={3}>{p.plant}</text>
                      <text x={x} y={y + 20} textAnchor="middle" fontSize="9.5" fill="hsl(var(--muted-foreground))" paintOrder="stroke" stroke="hsl(var(--card))" strokeWidth={3}>{p.city}</text>
                      <title>{`${p.plant} ${p.plant_name} (${p.company_code}) · ${p.plant_role}`}</title>
                    </g>
                  );
                })}
              </svg>
            </div>
            <div className="mt-2 flex flex-wrap gap-4 text-[length:var(--text-ui-xs)] text-muted-foreground">
              <span><span className="mr-1 inline-block h-2 w-4 rounded bg-primary" />Intracompany</span>
              <span><span className="mr-1 inline-block h-2 w-4 rounded bg-[hsl(var(--db-orange))]" />Intercompany</span>
              <span>● manufacturing plant · ○ distribution centre</span>
            </div>
          </Card>
          <Card title={`Lane matrix: ${m.label}`} testId="lane-matrix">
            <div className="overflow-x-auto">
              <table className="data text-[length:var(--text-ui-sm)]">
                <thead><tr><th>Supplying ↓ / Receiving →</th>{d.receiving.map((r) => <th key={r} className="num mono">{r}</th>)}</tr></thead>
                <tbody>
                  {d.matrix.map((row) => (
                    <tr key={row.supplying_plant}>
                      <td className="mono font-bold">{row.supplying_plant}</td>
                      {d.receiving.map((r) => {
                        const c = row.cells[r];
                        const v = c ? m.get(c) : 0;
                        const alpha = c ? 0.08 + (v / max) * 0.6 : 0;
                        return (
                          <td key={r} className={cx("num", c && "font-semibold")} style={{ background: c ? `hsl(var(--primary) / ${alpha})` : undefined }}
                            title={c ? `${c.lane}: ${c.sto_count} STOs, ${c.divisions}` : "no lane"}>
                            {c ? m.fmt(v) : ""}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card title="Lanes">
            <div className="overflow-x-auto">
              <table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>Lane</th><th>Type</th><th>Divisions</th><th className="num">STOs</th><th className="num">Open items</th><th className="num">Requested</th><th className="num">Dispatched</th><th className="num">Received</th><th className="num">In transit</th><th className="num">Awaiting</th>{!restricted && <th className="num">In-transit USD</th>}<th className="num">Oldest (d)</th></tr></thead>
                <tbody>
                  {d.lanes.map((l) => (
                    <tr key={l.lane} className={hover === l.lane ? "bg-muted" : ""} onMouseEnter={() => setHover(l.lane)} onMouseLeave={() => setHover(null)}>
                      <td className="mono">{l.lane}<div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{l.supplying_plant_name} → {l.receiving_plant_name}</div></td>
                      <td>{l.transfer_type}</td><td>{l.divisions}</td><td className="num">{l.sto_count}</td><td className="num">{l.open_item_count}</td>
                      <td className="num">{qty(l.requested_qty)}</td><td className="num">{qty(l.shipped_qty)}</td><td className="num">{qty(l.received_qty)}</td>
                      <td className="num font-bold text-primary">{qty(l.in_transit_qty)}</td><td className="num text-warning">{qty(l.awaiting_shipment_qty)}</td>
                      {!restricted && <td className="num">{usd(l.in_transit_value_usd)}</td>}<td className="num">{l.max_in_transit_age_days || "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
