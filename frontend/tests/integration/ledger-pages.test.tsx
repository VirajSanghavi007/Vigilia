// Transactions and Customers pages against the fake ledger API
// (tests/fakeLedgerApi.ts): real App, real routing, real hooks and client,
// with fetch answered in memory by the same filter/order/cursor rules.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { paths } from "../../src/routes";
import { installFakeLedgerApi, type FakeApi } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

function open(path: string) {
  const api = installFakeLedgerApi();
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
  return { api, user: userEvent.setup() };
}
const region = (name: string) => screen.getByRole("region", { name });
const rows = (name: string) => within(region(name)).getAllByRole("row").slice(1);
const firstCells = (name: string) => rows(name).map((r) => within(r).getAllByRole("cell")[0].textContent);
const footer = (name: string) => within(region(name)).getByText(/^(Showing|No )/).textContent;
const lastCall = (api: FakeApi, path: string) => api.calls.filter((u) => u.pathname === path).at(-1)!;
const kpi = (label: string) => screen.getByText(label, { selector: ".kpi-label" }).closest(".kpi") as HTMLElement;

describe("transactions page", () => {
  const T = "Transaction monitoring";
  const loaded = () => screen.findByText("1030");

  it("shows real ledger rows newest first, with summary totals and no invented scores", async () => {
    open(paths.transactions);
    await loaded();
    expect(firstCells(T)[0]).toBe("1030Account 7001");
    expect(rows(T)).toHaveLength(25);
    expect(footer(T)).toBe("Showing 1–25 of 30 transactions");
    expect(within(region(T)).getByText("30 transactions")).toBeInTheDocument();
    expect(kpi("Transaction volume")).toHaveTextContent("$46.5K");
    expect(kpi("Transaction volume")).toHaveTextContent("Jan 1, 2026 to Jan 30, 2026");
    expect(kpi("Cross-border volume")).toHaveTextContent("$14.5K");
    expect(kpi("Cross-border volume")).toHaveTextContent("31.2% of volume");
    for (const label of ["Flagged transactions", "High-risk transactions", "Screening coverage"]) {
      expect(kpi(label)).toHaveTextContent("Not yet");
    }
    // Score and Status come from pipelines that don't exist: every row says so.
    expect(within(region(T)).getAllByText("Not available yet")).toHaveLength(50);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Live ledger");
  });

  it("pages forward with the server's cursor and back again", async () => {
    const { api, user } = open(paths.transactions);
    await loaded();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("1005");
    expect(lastCall(api, "/v1/transactions").searchParams.get("cursor")).toBe("25");
    expect(footer(T)).toBe("Showing 26–30 of 30 transactions");
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Previous page" }));
    await loaded();
    expect(footer(T)).toBe("Showing 1–25 of 30 transactions");
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
  });

  it("sends channel, direction, corridor and sort to the API and restarts at page 1", async () => {
    const { api, user } = open(paths.transactions);
    await loaded();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("1005");
    await user.selectOptions(screen.getByRole("combobox", { name: "Channel" }), "Wire international");
    await waitFor(() => expect(footer(T)).toBe("Showing 1–10 of 10 transactions"));
    expect(lastCall(api, "/v1/transactions").searchParams.getAll("channel")).toEqual(["wire_international"]);
    expect(lastCall(api, "/v1/transactions").searchParams.get("cursor")).toBeNull();
    expect(lastCall(api, "/v1/transactions/summary").searchParams.getAll("channel")).toEqual(["wire_international"]);

    await user.selectOptions(screen.getByRole("combobox", { name: "Direction" }), "Internal");
    await waitFor(() => expect(lastCall(api, "/v1/transactions").searchParams.get("direction")).toBe("internal"));

    await user.click(screen.getByRole("button", { name: /Date: Newest first/ }));
    await waitFor(() => expect(firstCells(T)[0]).toBe("1003Account 7002"));
    expect(lastCall(api, "/v1/transactions").searchParams.get("order")).toBe("oldest");
    expect(screen.getByRole("columnheader", { name: /Date/ })).toHaveAttribute("aria-sort", "ascending");
  });

  it("filters to cross-border through More filters", async () => {
    const { api, user } = open(paths.transactions);
    await loaded();
    await user.click(screen.getByRole("button", { name: /More filters/ }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Corridor" }), "Cross-border");
    await waitFor(() => expect(footer(T)).toBe("Showing 1–10 of 10 transactions"));
    expect(lastCall(api, "/v1/transactions").searchParams.get("cross_border")).toBe("true");
  });

  it("searches one numeric ID on Enter and rejects anything else without a request", async () => {
    const { api, user } = open(paths.transactions);
    await loaded();
    const box = screen.getByRole("textbox", { name: "Search transactions" });
    const before = api.calls.length;
    await user.type(box, "abc{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("Enter a numeric ID");
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(api.calls.length).toBe(before);

    await user.clear(box);
    await user.type(box, "9004{Enter}");
    await waitFor(() => expect(footer(T)).toBe("Showing 1–1 of 1 transactions"));
    expect(lastCall(api, "/v1/transactions").searchParams.get("q")).toBe("9004");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    await user.clear(box); // emptying the box clears the search immediately
    await waitFor(() => expect(footer(T)).toBe("Showing 1–25 of 30 transactions"));
  });

  it("opens a snapshot built from the row and narrows to that customer", async () => {
    const { api, user } = open(paths.transactions);
    await loaded();
    await user.click(within(rows(T)[0]).getByRole("button", { name: "View" }));
    const snap = region("Selected transaction snapshot");
    expect(snap).toHaveTextContent("Customer 501 (Individual) moved $3,000.05 to internal account 9029 by wire international (domestic, US) on Jan 30, 2026 10:00:00 UTC.");
    expect(within(snap).getByText("Not available yet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "All transactions for customer 501" }));
    await waitFor(() => expect(footer(T)).toBe("Showing 1–8 of 8 transactions"));
    expect(lastCall(api, "/v1/transactions").searchParams.get("customer_id")).toBe("501");
    expect(screen.queryByRole("region", { name: "Selected transaction snapshot" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filter" }));
    await waitFor(() => expect(footer(T)).toBe("Showing 1–25 of 30 transactions"));
  });

  it("starts filtered when linked with ?customer=", async () => {
    const { api } = open(`${paths.transactions}?customer=503`);
    await waitFor(() => expect(footer(T)).toBe("Showing 1–7 of 7 transactions"));
    expect(lastCall(api, "/v1/transactions").searchParams.get("customer_id")).toBe("503");
    expect(screen.getByText("Customer 503")).toBeInTheDocument();
  });

  it("says what to do when the database is down", async () => {
    const api = installFakeLedgerApi();
    api.failWith(503, "Ledger database unavailable");
    render(<MemoryRouter initialEntries={[paths.transactions]}><App /></MemoryRouter>);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Ledger database unavailable");
    expect(alert).toHaveTextContent("docker compose up -d postgres");
    expect(kpi("Transaction volume")).toHaveTextContent("Unavailable");
    expect(screen.queryByText("No transactions match these filters")).not.toBeInTheDocument();
  });
});

describe("customers page", () => {
  const C = "Customer risk directory";
  const loaded = () => screen.findByText("500");

  it("shows ledger customers with profile tiers, linked activity and honest gaps", async () => {
    open(paths.customers);
    await loaded();
    expect(rows(C)).toHaveLength(25);
    expect(footer(C)).toBe("Showing 1–25 of 30 customers");
    expect(within(rows(C)[0]).getAllByRole("cell")[1]).toHaveTextContent("High");
    expect(within(rows(C)[0]).getAllByRole("cell")[4]).toHaveTextContent("1 accounts · 100 transactions");
    expect(kpi("Customers")).toHaveTextContent("30");
    expect(kpi("Customers")).toHaveTextContent("20 Individual · 6 Corporate · 4 MSB");
    expect(kpi("High-risk tier")).toHaveTextContent("33.3% of customers");
    for (const label of ["KYC reviews due", "Pending evidence", "KYC completion"]) expect(kpi(label)).toHaveTextContent("Not yet");
    // KYC status, last review and owner: three per row.
    expect(within(region(C)).getAllByText("Not available yet")).toHaveLength(75);
    const dist = region("Portfolio risk distribution");
    expect(dist).toHaveTextContent("30 customers");
    for (const t of ["High", "Medium", "Low"]) expect(within(dist).getByText(t, { exact: false })).toBeInTheDocument();
  });

  it("filters by risk tier and type through the API", async () => {
    const { api, user } = open(paths.customers);
    await loaded();
    await user.selectOptions(screen.getByRole("combobox", { name: "Risk tier" }), "High");
    await waitFor(() => expect(footer(C)).toBe("Showing 1–10 of 10 customers"));
    expect(lastCall(api, "/v1/customers").searchParams.getAll("risk_tier")).toEqual(["high"]);
    expect(region("Portfolio risk distribution")).toHaveTextContent("10 matching customers");
    // All 10 matches are high tier and none low, so reading the wrong tier shows 0%.
    await waitFor(() => expect(kpi("High-risk tier")).toHaveTextContent("100.0% of customers"));
    await user.selectOptions(screen.getByRole("combobox", { name: "Type" }), "MSB");
    await waitFor(() => expect(footer(C)).toBe("Showing 1–1 of 1 customers"));
    expect(lastCall(api, "/v1/customers/summary").searchParams.getAll("customer_type")).toEqual(["msb"]);
  });

  it("shows the selected customer's ledger profile and links to their transactions", async () => {
    const { user } = open(paths.customers);
    await loaded();
    await user.click(within(rows(C)[0]).getByRole("button", { name: "View" }));
    const sel = region("Selected customer");
    for (const t of ["Corporate", "Commercial", "Wholesale trade", "Jan 2, 2024", "Open"]) expect(sel).toHaveTextContent(t);
    expect(region("Linked records")).toHaveTextContent("not built yet");
    await user.click(within(sel).getByRole("link", { name: "View transactions" }));
    await waitFor(() => expect(footer("Transaction monitoring")).toBe("Showing 1–8 of 8 transactions"));
    expect(screen.getByText("Customer 500")).toBeInTheDocument();
  });
});
