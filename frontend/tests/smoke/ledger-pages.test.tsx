import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { paths } from "../../src/routes";
import { installFakeLedgerApi } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

describe("ledger pages smoke", () => {
  it.each([
    [paths.transactions, "Transactions", "1030", "Transaction monitoring", ["Selected transaction snapshot", "Recommended next step"]],
    [paths.customers, "Customers", "500", "Customer risk directory", ["Selected customer", "Linked records"]],
  ])("%s loads from the API, opens a row and logs no errors", async (path, title, firstId, table, detail) => {
    installFakeLedgerApi();
    const errors = vi.spyOn(console, "error");
    render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
    expect(screen.getByRole("heading", { level: 1, name: new RegExp(`^${title}`) })).toBeInTheDocument();
    await screen.findByText(firstId);
    const firstRow = within(screen.getByRole("region", { name: table })).getAllByRole("row")[1];
    await userEvent.setup().click(within(firstRow).getByRole("button", { name: "View" }));
    for (const r of detail) expect(screen.getByRole("region", { name: r })).toBeInTheDocument();
    expect(errors).not.toHaveBeenCalled();
    errors.mockRestore();
  });
});
