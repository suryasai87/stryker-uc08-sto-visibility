import { useContext, useMemo } from "react";
import { Card, ErrorBanner, PageHeader, Skeleton, SourcePill } from "../components/ui";
import { useApi } from "../lib/api";
import { AppContext } from "../lib/context";
import { qty } from "../lib/format";
import { ErExplorer, toErModel } from "../modules/datamodel";

interface Payload {
  schemas: { name: string; tables: { name: string; full_name: string; layer: string; comment: string; row_count: number | null; domain: string; columns: unknown[] }[] }[];
  lakebase: { schema: string; tables: { name: string; full_name: string; comment: string; row_count: number | null; domain: string; columns: unknown[] }[] };
  notes?: string[];
}

export default function DataModel() {
  const { data, loading, error, reload } = useApi<Payload>("/api/data-model");
  const { theme } = useContext(AppContext);
  const model = useMemo(() => toErModel(data?.data ?? {}), [data]);
  const d = data?.data;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  const rows = [
    ...(d?.schemas ?? []).flatMap((s) => s.tables.map((t) => ({ ...t, store: "Unity Catalog", layer: s.name }))),
    ...(d?.lakebase?.tables ?? []).map((t) => ({ store: "Lakebase", layer: "lakebase", ...t })),
  ];
  return (
    <div className="space-y-4">
      <PageHeader title="Data model" source={data?.source} note={data?.note}
        subtitle="Architecture → Domains → Entities → Columns. SAP stays the system of record outside the boundary; bronze lands it as-is, silver conforms it, gold publishes the STO data products and Lakebase holds the workflow. Descriptions are the Unity Catalog comments." />
      {loading && !d ? <Skeleton rows={10} /> : (
        <ErExplorer model={model} filePrefix="stryker-uc08-data-model" dark={theme === "dark"} height={640} sourceSlot={<SourcePill source={data?.source} note={data?.note} />} />
      )}
      <Card title={`${rows.length} tables`} testId="table-listing">
        <div className="overflow-x-auto">
          <table className="data w-full text-[length:var(--text-ui-sm)]">
            <thead><tr><th>Store</th><th>Layer</th><th>Table</th><th>Domain</th><th className="num">Rows</th><th className="num">Columns</th><th>Description</th></tr></thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.full_name}><td>{t.store}</td><td>{t.layer}</td><td className="mono">{t.name}</td><td>{t.domain}</td><td className="num">{t.row_count === null ? "–" : qty(t.row_count)}</td>
                  <td className="num">{t.columns.length}</td><td className="!whitespace-normal min-w-[320px] text-muted-foreground">{t.comment}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
