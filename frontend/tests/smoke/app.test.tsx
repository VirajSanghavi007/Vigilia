import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { installFakeLedgerApi } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

describe("dashboard smoke", () => {
  it("renders every section from the ledger without errors", async () => {
    installFakeLedgerApi();
    const errors = vi.spyOn(console, "error");
    render(<MemoryRouter><App /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: /Financial Crime Overview/ })).toBeInTheDocument();
    // Default range is month to date: all 30 fake transactions, Jan 1 to Jan 30.
    expect((await screen.findAllByText("$46.5K")).length).toBeGreaterThan(0);
    expect(screen.getByText("Jan 1 to Jan 30, 2026")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "False-positive rate" })).toHaveTextContent("needs alert dispositions");
    expect(screen.getAllByText(/Not available yet/)).toHaveLength(1);
    expect(screen.getByRole("link", { name: "ALT-000030" })).toHaveAttribute("href", "/alerts/ALT-000030");
    for (const title of [
      "Risk trend", "Transaction monitoring", "Alert severity",
      "Alert typology breakdown", "Geographic risk", "Recent activity", "Top alerts",
    ]) {
      expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    }
    expect(await screen.findByText(/Data as of Jan 30, 2026/)).toBeInTheDocument();
    expect(errors).not.toHaveBeenCalled();
  });
});
