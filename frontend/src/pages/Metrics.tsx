import { Link } from "react-router-dom";
import { Badge, Card, ErrorBanner, PageHeader, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import type { Rule } from "../lib/types";

interface Metric { metric_id: string; business_measure: string; category: string; definition: string; sap_source: string; formula: string; grain: string; unit: string; lifecycle_stage: string; recon_check: string; reuse_note: string; version: string }
interface Status { status: string; precedence: number; stage_no: number; rule: string; meaning: string; is_open: boolean }
interface Mvt { BWART: string; movement_name: string; movement_class: string | null; quantity_sign: number; is_reversal: boolean; reverses_bwart: string | null; procedure: string; transfer_scope: string }
interface Payload { metrics: Metric[]; statuses: Status[]; movement_types: Mvt[]; rules: Rule[] }

const CAT_TONE: Record<string, string> = { Quantity: "Confirmed", Value: "Completed", Ageing: "Partially shipped", Status: "Delivery created" };

export default function Metrics() {
  const { data, loading, error, reload } = useApi<Payload>("/api/metrics");
  const d = data?.data;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  return (
    <div className="space-y-4">
      <PageHeader title="Metric dictionary" source={data?.source} note={data?.note}
        subtitle="Common, division-agnostic definitions for stock transfer reporting: each business measure with its SAP source, formula and the reconciliation check that proves it. Division, plant and company code are dimensions on every measure, never filters inside a definition." />
      {loading && !d ? <Skeleton rows={10} /> : d && (
        <>
          <Card title="Business measures" testId="metric-table">
            <div className="overflow-x-auto">
              <table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>Measure</th><th>Category</th><th>Definition</th><th>SAP source</th><th>Formula</th><th>Stage</th><th>Proven by</th><th>Ver.</th></tr></thead>
                <tbody>
                  {d.metrics.map((m) => (
                    <tr key={m.metric_id} className="align-top">
                      <td className="!whitespace-normal min-w-[160px]"><div className="font-bold">{m.business_measure}</div><div className="mono text-[length:var(--text-ui-xs)] text-muted-foreground">{m.metric_id} · {m.unit}</div></td>
                      <td><Badge tone={CAT_TONE[m.category]}>{m.category}</Badge></td>
                      <td className="!whitespace-normal min-w-[240px]">{m.definition}</td>
                      <td className="mono !whitespace-normal min-w-[200px] text-[length:var(--text-ui-xs)]">{m.sap_source}</td>
                      <td className="mono !whitespace-normal min-w-[220px] text-[length:var(--text-ui-xs)]">{m.formula}</td>
                      <td>{m.lifecycle_stage}</td>
                      <td><Link to="/reconciliation" className="mono text-primary hover:underline">{m.recon_check}</Link></td>
                      <td className="mono">{m.version}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-[length:var(--text-ui-xs)] text-muted-foreground">{d.metrics[0]?.reuse_note}</p>
          </Card>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Lifecycle status rules (first match wins)" testId="status-rules">
              <table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>#</th><th>Status</th><th>Rule</th><th>Meaning</th><th>Open?</th></tr></thead>
                <tbody>
                  {d.statuses.map((s) => (
                    <tr key={s.status} className="align-top"><td className="mono">{s.precedence}</td><td><Badge>{s.status}</Badge></td><td className="mono !whitespace-normal text-[length:var(--text-ui-xs)]">{s.rule}</td>
                      <td className="!whitespace-normal">{s.meaning}</td><td>{s.is_open ? "yes" : "no"}</td></tr>
                  ))}
                </tbody>
              </table>
            </Card>
            <Card title="Movement types (governed classification)" testId="movement-types">
              <table className="data w-full text-[length:var(--text-ui-sm)]">
                <thead><tr><th>BWART</th><th>Name</th><th>Class</th><th className="num">Sign</th><th>Reverses</th><th>Procedure</th><th>Scope</th></tr></thead>
                <tbody>
                  {d.movement_types.map((m) => (
                    <tr key={m.BWART} className={m.movement_class ? "" : "opacity-60"}><td className="mono font-bold">{m.BWART}</td><td className="!whitespace-normal">{m.movement_name}</td>
                      <td>{m.movement_class ?? "not STO"}</td><td className="num mono">{m.quantity_sign > 0 ? "+1" : m.quantity_sign < 0 ? "−1" : "0"}</td><td className="mono">{m.reverses_bwart ?? "–"}</td><td>{m.procedure}</td><td>{m.transfer_scope}</td></tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
          <Card title="Exception rules (recommend; people decide)">
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {d.rules.map((r) => (
                <div key={r.rule_code} className="rounded-lg border border-border p-3">
                  <div className="mono text-[length:var(--text-ui-xs)] text-primary">{r.rule_code}</div>
                  <div className="font-bold">{r.name}</div>
                  <div className="mt-1 text-[length:var(--text-ui-sm)] text-muted-foreground">{r.summary}</div>
                </div>
              ))}
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
