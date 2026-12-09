import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SourcePill } from "../components/ui";
import exceptionDetail from "../test/fixtures/exception_detail.json";
import exceptions from "../test/fixtures/exceptions.json";
import inTransit from "../test/fixtures/in_transit.json";
import metrics from "../test/fixtures/metrics.json";
import overview from "../test/fixtures/overview.json";
import reconciliation from "../test/fixtures/reconciliation.json";
import sto from "../test/fixtures/sto_4900012005.json";
import stos from "../test/fixtures/stos.json";
import { installFetch, ME, renderAt } from "../test/render";
import { render } from "@testing-library/react";
import Exceptions from "./Exceptions";
import InTransit from "./InTransit";
import Metrics from "./Metrics";
import Overview from "./Overview";
import Reconciliation from "./Reconciliation";
import StoDetail from "./StoDetail";
import StoExplorer from "./StoExplorer";

afterEach(() => vi.unstubAllGlobals());

describe("Overview", () => {
  it("shows the requested / dispatched / in-transit / awaiting position with the source pill", async () => {
    installFetch({ "/api/overview": overview });
    renderAt(<Overview />);
    const t = (overview as { data: { totals: Record<string, number> } }).data.totals;
    expect(await screen.findByTestId("kpi-in-transit")).toHaveTextContent(t.in_transit_qty.toLocaleString("en-US"));
    expect(screen.getByTestId("kpi-requested")).toHaveTextContent(t.requested_qty.toLocaleString("en-US"));
    expect(screen.getByTestId("kpi-awaiting")).toHaveTextContent(t.awaiting_shipment_qty.toLocaleString("en-US"));
    expect(screen.getByTestId("source-pill")).toHaveAttribute("data-source", "lakebase");
    expect(within(screen.getByTestId("by-status")).getByText("Partially shipped")).toBeInTheDocument();
  });
});

describe("STO explorer", () => {
  it("lists every STO item and switches to the document grain", async () => {
    installFetch({ "/api/stos": stos });
    renderAt(<StoExplorer />, { path: "/stos", route: "/stos" });
    const rows = await screen.findAllByTestId(/^sto-row-/);
    expect(rows).toHaveLength(35);
    fireEvent.click(screen.getByTestId("grain-documents"));
    expect(within(screen.getByTestId("doc-table")).getAllByRole("row")).toHaveLength(26);
  });

  it("sends the status filter to the API", async () => {
    const calls = installFetch({ "/api/stos": stos });
    renderAt(<StoExplorer />, { path: "/stos", route: "/stos" });
    await screen.findAllByTestId(/^sto-row-/);
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "Completed" } });
    await waitFor(() => expect(calls.some((c) => c.url.includes("status=Completed"))).toBe(true));
  });
});

describe("STO detail", () => {
  it("draws the lifecycle and the reversal trace", async () => {
    installFetch({ "/api/stos/4900012005": sto });
    renderAt(<StoDetail />, { path: "/stos/4900012005", route: "/stos/:ebeln" });
    const tl = await screen.findByTestId("timeline");
    expect(within(tl).getAllByRole("listitem").filter((li) => li.parentElement === tl)).toHaveLength(7);
    expect(within(tl).getByText("In transit")).toBeInTheDocument();
    const mv = screen.getByTestId("movements");
    expect(mv).toHaveTextContent("reverses 4900100006/2026/0001");
    expect(mv).toHaveTextContent("reversed by 4900100007/2026/0001");
  });
});

describe("In-transit monitor", () => {
  it("ages stock against the lane standard", async () => {
    installFetch({ "/api/in-transit": inTransit });
    renderAt(<InTransit />, { path: "/in-transit", route: "/in-transit" });
    const table = await screen.findByTestId("in-transit-table");
    expect(within(table).getAllByRole("row").length).toBeGreaterThan(5);
    expect(table).toHaveTextContent("68d");
  });
});

describe("Reconciliation", () => {
  it("shows every check passing with the naive figure that would have been reported", async () => {
    installFetch({ "/api/reconciliation": reconciliation });
    renderAt(<Reconciliation />, { path: "/reconciliation", route: "/reconciliation" });
    expect(await screen.findByTestId("recon-passed")).toHaveTextContent("20 / 20");
    const row = screen.getByTestId("check-GI_NET");
    expect(row).toHaveTextContent("PASS");
    expect(row).toHaveTextContent("3,386");
    fireEvent.click(screen.getByTestId("check-BILLED_QTY"));
    expect(screen.getByTestId("recon-items")).toHaveTextContent("VBRP naive");
  });
});

describe("Metric dictionary", () => {
  it("lists definitions with their SAP source and proving check", async () => {
    installFetch({ "/api/metrics": metrics });
    renderAt(<Metrics />, { path: "/metrics", route: "/metrics" });
    const t = await screen.findByTestId("metric-table");
    expect(t).toHaveTextContent("Dispatched quantity");
    expect(t).toHaveTextContent("GI_NET");
    expect(screen.getByTestId("status-rules")).toHaveTextContent("Administratively closed");
  });
});

describe("Exceptions workflow", () => {
  const routes = { "/api/exceptions?": exceptions, "/api/exceptions/": exceptionDetail };

  it("requires a reason before an approval and sends the version it loaded", async () => {
    const calls = installFetch(routes, { [`POST /api/exceptions/${(exceptionDetail as { data: { case: { case_id: number } } }).data.case.case_id}/decision`]: { status: 200, body: { source: "lakebase", data: {} } } });
    const c = (exceptionDetail as { data: { case: { case_id: number; version: number } } }).data.case;
    renderAt(<Exceptions />, { path: `/exceptions?case=${c.case_id}`, route: "/exceptions" });
    await screen.findByTestId("recommendation");
    fireEvent.click(screen.getByTestId("btn-approve"));
    const confirm = await screen.findByTestId("btn-confirm-decision");
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByTestId("decision-reason"), { target: { value: "Agree with the rule" } });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    await waitFor(() => expect(calls.some((x) => x.method === "POST" && x.url.endsWith("/decision"))).toBe(true));
    const post = calls.find((x) => x.method === "POST")!;
    expect(post.body).toMatchObject({ decision: "approve", reason: "Agree with the rule", expected_version: c.version });
  });

  it("surfaces a 409 conflict instead of failing silently", async () => {
    const c = (exceptionDetail as { data: { case: { case_id: number } } }).data.case;
    installFetch(routes, { [`POST /api/exceptions/${c.case_id}/comment`]: { status: 409, body: { detail: "Case changed since you loaded it" } } });
    renderAt(<Exceptions />, { path: `/exceptions?case=${c.case_id}`, route: "/exceptions" });
    await screen.findByTestId("recommendation");
    fireEvent.change(screen.getByTestId("comment-text"), { target: { value: "hello" } });
    fireEvent.click(screen.getByTestId("btn-comment"));
    expect(await screen.findByText("Case changed since you loaded it")).toBeInTheDocument();
  });

  it("hides decisions from a business viewer", async () => {
    const c = (exceptionDetail as { data: { case: { case_id: number } } }).data.case;
    installFetch(routes);
    const viewer = { ...ME, view_as: "viewer", permissions: Object.fromEntries(Object.keys(ME.permissions).map((k) => [k, k === "read" || k === "see_values"])) };
    renderAt(<Exceptions />, { path: `/exceptions?case=${c.case_id}`, route: "/exceptions", me: viewer });
    await screen.findByTestId("recommendation");
    expect(screen.queryByTestId("btn-approve")).not.toBeInTheDocument();
    expect(screen.queryByTestId("btn-detect")).not.toBeInTheDocument();
  });
});

describe("Source pill", () => {
  it("is amber and explicit when degraded", () => {
    render(<SourcePill source="synthetic" note="warehouse down" />);
    expect(screen.getByTestId("source-pill")).toHaveTextContent("Synthetic (degraded)");
  });
});
