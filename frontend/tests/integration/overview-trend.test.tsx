import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../../src/App";
import { installFakeLedgerApi, type FakeApi } from "../fakeLedgerApi";

// jsdom gives charts no size, so recharts draws nothing; swap the line chart
// for a stub that shows which days it was handed.
vi.mock("recharts", async (original) => ({
  ...(await original<typeof import("recharts")>()),
  LineChart: ({ data }: { data: { date: string }[] }) => <output data-testid="line-days">{data.map((d) => d.date).join(",")}</output>,
}));

afterEach(() => vi.unstubAllGlobals());

function renderOverview() {
  const api = installFakeLedgerApi();
  render(<MemoryRouter><App /></MemoryRouter>);
  return { api, user: userEvent.setup() };
}
const days = () => screen.getByTestId("line-days").textContent!.split(",");
/** The query params of the latest call to one endpoint. */
const lastCall = (api: FakeApi, path: string) => api.calls.filter((u) => u.pathname === path).at(-1)?.searchParams;
const range = () => screen.getByRole("combobox", { name: "Date range" });
/** One KPI card, found by its label. */
const kpi = (label: string) => screen.getByText(label, { selector: ".kpi-label" }).closest(".kpi") as HTMLElement;

describe("overview from the ledger", () => {
  it("follows the header date range", async () => {
    const { api, user } = renderOverview();
    // Month to date by default: the fake ledger runs Jan 1 to Jan 30.
    await screen.findByTestId("line-days", undefined, { timeout: 5000 });
    expect(days()).toHaveLength(30);
    expect(days()[0]).toBe("Jan 1");
    await user.selectOptions(range(), "7d");
    await waitFor(() => expect(days()).toEqual(["Jan 24", "Jan 25", "Jan 26", "Jan 27", "Jan 28", "Jan 29", "Jan 30"]));
    expect(lastCall(api, "/v1/analytics/risk-trend")!.get("range")).toBe("7d");
    await user.selectOptions(range(), "today");
    await waitFor(() => expect(days()).toEqual(["Jan 30"]));
    expect(lastCall(api, "/v1/dashboard")!.get("range")).toBe("today");
  });

  it("shows real KPIs with the change against the previous period", async () => {
    const { user } = renderOverview();
    await screen.findByText("Jan 1 to Jan 30, 2026");
    // Nothing before Jan 1, so the month has no prior data.
    expect(screen.getAllByText("no prior data").length).toBeGreaterThan(0);
    await user.selectOptions(range(), "7d");
    // Jan 24-30 (tx 1024..1030) against Jan 17-23 (tx 1017..1023): same count, more volume.
    await screen.findByText("Jan 24 to Jan 30, 2026");
    expect(within(screen.getByRole("region", { name: "Key metrics" })).getAllByText("vs. previous 7 days")).toHaveLength(4);
    // 7 transactions in each week: value "7", delta "0.0%".
    expect(kpi("Transactions")).toHaveTextContent("70.0%");
    // Sum of amounts 24..30 vs 17..23 (x $100, plus 5 cents each): 189 vs 140.
    expect(kpi("Volume")).toHaveTextContent("$18.9K+35.0%");
  });

  it("shows alert counts and ranked detail links, then updates them for Today", async () => {
    const { user } = renderOverview();
    await screen.findByText("Jan 1 to Jan 30, 2026");
    for (const [label, value] of [["Flagged transactions", "5"], ["High-risk alerts", "2"], ["Open cases", "1"], ["SLA breaches", "1"]]) {
      expect(within(kpi(label)).getByText(value, { selector: ".kpi-value" })).toBeInTheDocument();
    }
    expect(screen.getByRole("region", { name: "Alert severity" })).toHaveTextContent("4 alerts in scope");
    const typology = screen.getByRole("region", { name: "Alert typology breakdown" });
    expect(within(typology).getByText("Structuring").closest("li")).toHaveTextContent("50.0%");
    const top = screen.getByRole("region", { name: "Top alerts" });
    const rows = within(top).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getByRole("link").textContent)).toEqual(["ALT-000030", "ALT-000028", "ALT-000012"]);
    expect(rows[0]).toHaveTextContent("Individual 501StructuringCritical97$3,000.05");
    expect(within(rows[0]).getByRole("link")).toHaveAttribute("href", "/alerts/ALT-000030");
    await user.selectOptions(range(), "today");
    await screen.findByText("1 alert in scope");
    expect(kpi("Open cases")).toHaveTextContent("0");
    expect(within(screen.getByRole("region", { name: "Top alerts" })).getAllByRole("row")).toHaveLength(2);
  });

  it("shows zeroes and empty panels when filters exclude all alerts", async () => {
    const { user } = renderOverview();
    await screen.findByText("Jan 1 to Jan 30, 2026");
    await user.selectOptions(range(), "today");
    await user.selectOptions(screen.getByRole("combobox", { name: "Business unit" }), "Payments & remittance");
    expect(await screen.findByText("No open alerts in the selected scope")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Alert typology breakdown" })).toHaveTextContent("No alerts in the selected scope");
    expect(screen.getByRole("region", { name: "Alert severity" })).toHaveTextContent("0 alerts in scope");
    expect(kpi("Flagged transactions")).toHaveTextContent("0");
  });

  it("sends the business unit and jurisdiction to every ledger panel", async () => {
    const { api, user } = renderOverview();
    await screen.findByTestId("line-days", undefined, { timeout: 5000 });
    await user.selectOptions(screen.getByRole("combobox", { name: "Business unit" }), "Payments & remittance");
    await user.selectOptions(screen.getByRole("combobox", { name: "Jurisdiction" }), "US");
    await waitFor(() => expect(lastCall(api, "/v1/dashboard")!.get("country")).toBe("US"));
    for (const path of ["/v1/dashboard", "/v1/analytics/risk-trend"]) {
      expect(lastCall(api, path)!.get("unit")).toBe("msb");
      expect(lastCall(api, path)!.get("country")).toBe("US");
    }
    // Every 4th fake transaction belongs to an msb: 7 of 30.
    await waitFor(() => expect(within(screen.getByRole("region", { name: "Geographic risk" })).getByText("7")).toBeInTheDocument());
  });

  it("refetches every panel when refresh is pressed", async () => {
    const { api, user } = renderOverview();
    await screen.findByTestId("line-days", undefined, { timeout: 5000 });
    const count = (path: string) => api.calls.filter((u) => u.pathname === path).length;
    const before = { dash: count("/v1/dashboard"), trend: count("/v1/analytics/risk-trend"), audit: count("/v1/audit") };
    await user.click(screen.getByRole("button", { name: "Refresh data" }));
    await waitFor(() => expect(count("/v1/dashboard")).toBe(before.dash + 1));
    expect(count("/v1/analytics/risk-trend")).toBe(before.trend + 1);
    expect(count("/v1/audit")).toBe(before.audit + 1);
  });

  it("says recent activity needs audit:read on a 403", async () => {
    const api = installFakeLedgerApi();
    api.reply("/v1/audit", { status: 403, body: { detail: "Missing permission audit:read" } });
    render(<MemoryRouter><App /></MemoryRouter>);
    const recent = screen.getByRole("region", { name: "Recent activity" });
    expect(await within(recent).findByText(/Needs audit:read/)).toBeInTheDocument();
    // The ledger panels still load.
    expect(await screen.findByText("Jan 1 to Jan 30, 2026")).toBeInTheDocument();
  });

  it("shows the API error instead of numbers when the ledger is down", async () => {
    const api = installFakeLedgerApi();
    api.failWith(503, "Ledger database unavailable");
    render(<MemoryRouter><App /></MemoryRouter>);
    expect((await screen.findAllByText(/Ledger database unavailable/)).length).toBeGreaterThan(0);
    expect(screen.queryByText("$46.5K")).not.toBeInTheDocument();
    expect(await screen.findByText(/Ledger unavailable/)).toBeInTheDocument();
    for (const name of ["Transaction monitoring", "Geographic risk", "Alert severity", "Alert typology breakdown", "Top alerts"]) {
      const panel = await screen.findByRole("region", { name });
      expect(within(panel).getByText(/Ledger database unavailable/)).toBeInTheDocument();
    }
  });
});
