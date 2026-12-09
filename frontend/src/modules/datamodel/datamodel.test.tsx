import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import payload from "../../test/fixtures/data_model.json";
import { fakeRaster } from "./__fixtures__/raster";
import { ErExplorer } from "./ErExplorer";
import { toErModel } from "./adapter";

const model = toErModel(payload);
const SLOW = { timeout: 8000 };

describe("UC08 data-model adapter", () => {
  it("keeps the declared domains, lanes, keys and relationships (nothing derived)", () => {
    expect(model.derived).toEqual({ domains: false, relationships: false, architecture: false, primaryKeys: false });
    expect(model.lanes.map((l) => l.id)).toEqual(["bronze", "reference", "silver", "gold", "lakebase"]);
    expect(model.tables.length).toBeGreaterThanOrEqual(49);
    const all = model.domains.flatMap((d) => d.tables);
    expect(new Set(all).size).toBe(all.length);
    expect(all.sort()).toEqual(model.tables.map((t) => t.id).sort());
    const gold = model.tables.find((t) => t.id === "gold.gold_sto_item")!;
    expect(gold).toMatchObject({ lane: "gold", primaryKey: ["sto_item_key"], label: "STO item position" });
    expect(model.relationships.some((r) => r.from.table === "silver.silver_goods_movement" && r.to.table === "silver.silver_goods_movement")).toBe(true);
    expect(model.architecture.nodes.find((n) => n.id === "sap")!.zone).toBe("outside");
  });
});

describe("ER explorer", () => {
  let restore: (() => void) | null = null;
  afterEach(() => {
    restore?.();
    restore = null;
  });

  it("zooms Architecture → Domains → Entities and back", async () => {
    render(<ErExplorer model={model} filePrefix="stryker-uc08-data-model" />);
    expect(screen.getByTestId("erd")).toHaveAttribute("data-level", "architecture");
    fireEvent.click(screen.getByTestId("erd-level-domain"));
    await waitFor(() => expect(screen.getByTestId("erd")).toHaveAttribute("data-level", "domain"));
    fireEvent.click(await screen.findByTestId("erd-domain-Movements & history", {}, SLOW));
    await waitFor(() => expect(screen.getByTestId("erd")).toHaveAttribute("data-level", "entity"), SLOW);
    expect(await screen.findByTestId("erd-table-silver.silver_goods_movement", {}, SLOW)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("erd-zoom-out"));
    await waitFor(() => expect(screen.getByTestId("erd")).toHaveAttribute("data-level", "domain"));
  });

  it("exports the current level as SVG (with the table names) and as a 2x PNG", async () => {
    const r = fakeRaster();
    const saved: { name: string; blob: Blob }[] = [];
    let last: Blob | null = null;
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    const origClick = HTMLAnchorElement.prototype.click;
    URL.createObjectURL = (b: Blob) => { last = b; return "blob:fake"; };
    URL.revokeObjectURL = () => {};
    HTMLAnchorElement.prototype.click = function (this: HTMLAnchorElement) { saved.push({ name: this.download, blob: last! }); };
    restore = () => { r.restore(); URL.createObjectURL = origCreate; URL.revokeObjectURL = origRevoke; HTMLAnchorElement.prototype.click = origClick; };
    render(<ErExplorer model={model} filePrefix="stryker-uc08-data-model" initialLevel="entity" />);
    fireEvent.click(screen.getByTestId("erd-export-svg"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded stryker-uc08-data-model-entities.svg"), SLOW);
    const svg = await saved[0].blob.text();
    for (const t of ["gold_sto_item", "bronze_sap_matdoc", "exception_case", "SAP S/4HANA"]) expect(svg).toContain(t);
    fireEvent.click(screen.getByTestId("erd-export-png"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded stryker-uc08-data-model-entities.png"), SLOW);
    expect(saved[1].blob.type).toBe("image/png");
  });
});
