import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../../src/App";
import { paths } from "../../src/routes";
import { installFakeLedgerApi } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

// Each ledger-backed insight page loads from the API and renders without errors.
describe("ledger insight pages smoke", () => {
  it.each([
    [paths.riskMap, "Risk map", "Activity by jurisdiction", "$46.5K"],
    [paths.riskTrend, "Risk trend", "Daily volume", "Jan 30, 2026"],
  ])("%s loads", async (path, title, region, text) => {
    const api = installFakeLedgerApi();
    const errors = vi.spyOn(console, "error");
    render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(title);
    expect((await screen.findAllByText(text, undefined, { timeout: 5000 })).length).toBeGreaterThan(0);
    expect(screen.getByRole("region", { name: region })).toBeInTheDocument();
    expect(api.requests.some((r) => r.startsWith("GET /v1/analytics/"))).toBe(true);
    expect(errors).not.toHaveBeenCalled();
  });

  it("typologies renders the detector gap without calling the API for counts", () => {
    const api = installFakeLedgerApi();
    render(<MemoryRouter initialEntries={[paths.typologies]}><App /></MemoryRouter>);
    expect(screen.getByRole("region", { name: "Alerts by typology" })).toHaveTextContent("needs the detector");
    expect(api.requests.some((r) => r.includes("/v1/analytics/"))).toBe(false);
  });
});
