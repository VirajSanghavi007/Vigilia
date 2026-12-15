import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../../src/App";
import { paths } from "../../src/routes";
import { installFakeLedgerApi, type FakeApi } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

function Where() {
  const l = useLocation();
  return <output data-testid="where">{l.pathname + l.search}</output>;
}
function at(path: string) {
  const api = installFakeLedgerApi();
  render(<MemoryRouter initialEntries={[path]}><App /><Where /></MemoryRouter>);
  return { api, user: userEvent.setup() };
}
const where = () => screen.getByTestId("where").textContent;
const box = () => screen.getByRole("textbox", { name: "Global search" });
const searches = (api: FakeApi) => api.calls.filter((u) => u.pathname === "/v1/search").map((u) => u.searchParams.get("q"));

describe("global search", () => {
  it("opens a single transaction hit on the transactions page", async () => {
    const { api, user } = at(paths.overview);
    await user.type(box(), " 1007 {Enter}");
    await waitFor(() => expect(where()).toBe(`${paths.transactions}?q=1007`));
    expect(searches(api)).toEqual(["1007"]);
    // The page picks the ID up from the URL and asks the ledger for it.
    expect(screen.getByRole("textbox", { name: "Search transactions" })).toHaveValue("1007");
    await waitFor(() => expect(api.calls.some((u) => u.pathname === "/v1/transactions" && u.searchParams.get("q") === "1007")).toBe(true));
  });

  it("opens a customer hit on the customers page", async () => {
    const { api, user } = at(paths.overview);
    await user.type(box(), "503{Enter}");
    await waitFor(() => expect(where()).toBe(`${paths.customers}?q=503`));
    expect(screen.getByRole("textbox", { name: "Search customers" })).toHaveValue("503");
    await waitFor(() => expect(api.calls.some((u) => u.pathname === "/v1/customers" && u.searchParams.get("q") === "503")).toBe(true));
  });

  it("lists several hits and opens the one picked", async () => {
    const { api, user } = at(paths.overview);
    api.reply("/v1/search", { body: { items: [
      { kind: "transaction", id: "42", label: "Transaction 42 (wire)" },
      { kind: "customer", id: "42", label: "Customer 42 (individual, KYC low)" },
    ] } });
    await user.type(box(), "42{Enter}");
    const results = await screen.findByRole("region", { name: "Search results" });
    expect(within(results).getAllByRole("link")).toHaveLength(2);
    await user.click(within(results).getByRole("link", { name: /Customer 42/ }));
    expect(where()).toBe(`${paths.customers}?q=42`);
    expect(screen.queryByRole("region", { name: "Search results" })).not.toBeInTheDocument();
  });

  it("says when nothing has that ID", async () => {
    const { user } = at(paths.overview);
    await user.type(box(), "999999{Enter}");
    expect(await screen.findByRole("region", { name: "Search results" })).toHaveTextContent("Nothing in the ledger has ID 999999.");
    expect(where()).toBe(paths.overview);
  });

  it("explains IDs-only without calling the API, and Escape closes it", async () => {
    const { api, user } = at(paths.overview);
    await user.type(box(), "acme corp{Enter}");
    expect(screen.getByRole("region", { name: "Search results" })).toHaveTextContent("IDs only for now");
    expect(searches(api)).toEqual([]);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Search results" })).not.toBeInTheDocument();
  });

  it("shows the API error when search fails", async () => {
    const { api, user } = at(paths.overview);
    api.reply("/v1/search", { status: 503, body: { detail: "Ledger database unavailable" } });
    await user.type(box(), "1001{Enter}");
    expect(await screen.findByRole("region", { name: "Search results" })).toHaveTextContent("Ledger database unavailable");
  });
});

describe("?q= on the ledger pages", () => {
  it("seeds the transactions search from the URL", async () => {
    const { api } = at(`${paths.transactions}?q=1030`);
    expect(screen.getByRole("textbox", { name: "Search transactions" })).toHaveValue("1030");
    await waitFor(() => expect(api.calls.some((u) => u.pathname === "/v1/transactions" && u.searchParams.get("q") === "1030")).toBe(true));
  });

  it("seeds the customers search from the URL", async () => {
    const { api } = at(`${paths.customers}?q=500`);
    expect(screen.getByRole("textbox", { name: "Search customers" })).toHaveValue("500");
    await waitFor(() => expect(api.calls.some((u) => u.pathname === "/v1/customers" && u.searchParams.get("q") === "500")).toBe(true));
  });
});
