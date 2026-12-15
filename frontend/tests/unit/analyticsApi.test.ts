import { render, screen, within } from "@testing-library/react";
import { createElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AlertSeverity, AlertTypologies } from "../../src/components/Charts";
import { Kpis, deltaTone } from "../../src/components/Kpis";
import { DashboardAlertPanel, TopAlerts } from "../../src/components/LedgerPanels";
import {
  PANEL_NAMES, alertKpiCards, fetchDashboard, formatDay, hourBars, kpiCards, pctChange, periodDays, periodLabel, refreshedAgo,
  scopeParams, searchLedger, trendSeries, type DashboardOut,
} from "../../src/lib/analyticsApi";

afterEach(() => vi.unstubAllGlobals());

const day = (start: string, end: string) => ({ start, end });

function dash(over: Partial<DashboardOut> = {}): DashboardOut {
  const kpis = { tx_count: 1200, volume_cents: 250_000_00, cross_border_count: 30, active_customers: 40 };
  return {
    as_of: "2026-01-07",
    scope: { period: day("2026-01-01", "2026-01-08"), unit: null, country: null },
    previous: day("2025-12-25", "2026-01-01"),
    kpis,
    previous_kpis: { tx_count: 1000, volume_cents: 0, cross_border_count: 40, active_customers: 40 },
    volume_by_hour: [],
    jurisdictions: [],
    flagged_transactions: 1_234, high_risk_alerts: 8, open_cases: 3, sla_breaches: 0,
    alert_severity: {}, typology_breakdown: {}, top_alerts: [],
    unavailable: [],
    ...over,
  };
}

describe("scopeParams", () => {
  const units = [{ value: "corporate", label: "Corporate banking" }, { value: "x_custom", label: "Custom unit" }];
  it("leaves All out", () => {
    expect(scopeParams({ range: "7d", unit: "All", jurisdiction: "All" })).toEqual({ range: "7d", unit: undefined, country: undefined });
  });
  it("maps a unit label to its customer type, preferring the API's labels", () => {
    expect(scopeParams({ range: "mtd", unit: "Custom unit", jurisdiction: "US" }, units)).toEqual({ range: "mtd", unit: "x_custom", country: "US" });
    // Not in scope-options: falls back to the built-in labels.
    expect(scopeParams({ range: "today", unit: "Payments & remittance", jurisdiction: "All" }, units).unit).toBe("msb");
  });
  it("drops a unit it cannot map instead of sending a label", () => {
    expect(scopeParams({ range: "today", unit: "Wealth", jurisdiction: "All" }).unit).toBeUndefined();
  });
});

describe("pure helpers", () => {
  it("pctChange", () => {
    expect(pctChange(150, 100)).toBe(50);
    expect(pctChange(50, 100)).toBe(-50);
    expect(pctChange(100, 100)).toBe(0);
    expect(pctChange(5, 0)).toBeNull();
  });
  it("periodDays counts the exclusive end", () => {
    expect(periodDays(day("2026-01-01", "2026-01-02"))).toBe(1);
    expect(periodDays(day("2025-12-25", "2026-01-01"))).toBe(7);
  });
  it("formatDay is UTC and never shifts a day", () => {
    expect(formatDay("2026-01-01")).toBe("Jan 1, 2026");
    expect(formatDay("2025-12-31")).toBe("Dec 31, 2025");
  });
  it("periodLabel", () => {
    expect(periodLabel(day("2026-01-01", "2026-01-02"))).toBe("Jan 1, 2026");
    expect(periodLabel(day("2025-12-26", "2026-01-02"))).toBe("Dec 26 to Jan 1, 2026");
  });
  it("refreshedAgo", () => {
    expect(refreshedAgo(0)).toBe("just now");
    expect(refreshedAgo(59_999)).toBe("just now");
    expect(refreshedAgo(60_000)).toBe("1 min ago");
    expect(refreshedAgo(59 * 60_000)).toBe("59 min ago");
    expect(refreshedAgo(60 * 60_000)).toBe("1 h ago");
    expect(refreshedAgo(150 * 60_000)).toBe("2 h ago");
  });
  it("hourBars and trendSeries turn cents into whole dollars", () => {
    expect(hourBars([{ hour: 3, tx_count: 2, volume_cents: 12_345 }])).toEqual([{ hour: 3, value: 123 }]);
    expect(trendSeries([{ day: "2026-01-02", high_cents: 150, medium_cents: 49, low_cents: 100_000 }]))
      .toEqual([{ date: "Jan 2", high: 2, medium: 0, low: 1000 }]);
  });
  it("names every panel the API can list as unavailable", () => {
    for (const p of ["flagged_transactions", "high_risk_alerts", "open_cases", "false_positive_rate", "sla_breaches", "alert_severity", "typology_breakdown", "top_alerts"]) {
      expect(PANEL_NAMES[p]).toBeTruthy();
    }
  });
});

describe("kpiCards", () => {
  it("formats scoped alert counts, including zero", () => {
    expect(alertKpiCards(dash()).map(({ id, label, value }) => [id, label, value])).toEqual([
      ["flagged_transactions", "Flagged transactions", "1,234"], ["high_risk_alerts", "High-risk alerts", "8"],
      ["open_cases", "Open cases", "3"], ["sla_breaches", "SLA breaches", "0"],
    ]);
  });
  it("builds four neutral cards with deltas against the previous period", () => {
    const cards = kpiCards(dash());
    expect(cards.map((c) => [c.id, c.label, c.value])).toEqual([
      ["tx_count", "Transactions", "1,200"],
      ["volume_cents", "Volume", "$250.0K"],
      ["cross_border_count", "Cross-border", "30"],
      ["active_customers", "Active customers", "40"],
    ]);
    expect(cards.map((c) => c.delta)).toEqual([20, null, -25, 0]);
    expect(cards.every((c) => c.sub === "vs. previous 7 days" && c.higherIsBetter === null)).toBe(true);
    expect(cards.map(deltaTone)).toEqual(["neutral", "neutral", "neutral", "neutral"]);
  });
  it("says day for a one-day period", () => {
    const cards = kpiCards(dash({ scope: { period: day("2026-01-07", "2026-01-08"), unit: null, country: null } }));
    expect(cards[0].sub).toBe("vs. previous day");
  });
});

describe("deltaTone", () => {
  it("is good or bad only when a direction is meaningful", () => {
    expect(deltaTone({ delta: 5, higherIsBetter: true })).toBe("good");
    expect(deltaTone({ delta: 5, higherIsBetter: false })).toBe("bad");
    expect(deltaTone({ delta: null, higherIsBetter: true })).toBe("neutral");
    expect(deltaTone({ delta: 5, higherIsBetter: null })).toBe("neutral");
  });
});

describe("alert panels", () => {
  it("keeps unavailable KPIs and charts on the notice path", () => {
    const d = dash({ unavailable: ["high_risk_alerts", "alert_severity"] });
    const renderSeverity = vi.fn(() => createElement(AlertSeverity, { counts: d.alert_severity }));
    render(createElement(Kpis, { kpis: alertKpiCards(d), showDelta: false, unavailable: d.unavailable }));
    render(createElement(DashboardAlertPanel, {
      load: { status: "ok", data: d }, panel: "alert_severity", title: "Alert severity", children: renderSeverity,
    }));
    expect(screen.getByRole("region", { name: "High-risk alerts" })).toHaveTextContent("Not available yet");
    expect(screen.getByRole("region", { name: "Alert severity" })).toHaveTextContent("Not available yet");
    expect(renderSeverity).not.toHaveBeenCalled();
    expect(screen.queryByText("no prior data")).not.toBeInTheDocument();
  });

  it("shows loading before rendering the panel", () => {
    const content = vi.fn(() => null);
    render(createElement(DashboardAlertPanel, {
      load: { status: "loading" }, panel: "top_alerts", title: "Top alerts", children: content,
    }));
    expect(screen.getByRole("region", { name: "Top alerts" })).toHaveTextContent("Loading top alerts");
    expect(content).not.toHaveBeenCalled();
  });

  it("shows severity zeroes and ranks typologies by count", () => {
    render(createElement(AlertSeverity, { counts: { high: 4 } }));
    render(createElement(AlertTypologies, { counts: { Structuring: 2, "Fan-in": 3, "Fan-out": 3 } }));
    const severity = screen.getByRole("region", { name: "Alert severity" });
    expect(within(severity).getByText("Critical").closest("li")).toHaveTextContent("Critical0");
    expect(within(severity).getByText("High").closest("li")).toHaveTextContent("High4");
    const typology = screen.getByRole("region", { name: "Alert typology breakdown" });
    expect(within(typology).getAllByRole("listitem").map((row) => row.firstElementChild?.firstElementChild?.textContent))
      .toEqual(["Fan-in", "Fan-out", "Structuring"]);
  });

  it("renders ranked alert values and their detail link", () => {
    render(createElement(MemoryRouter, null, createElement(TopAlerts, { alerts: [{
      id: "ALT-000009", customer_name: "Individual 42", severity: "low", typology: "Fan-in", score: 49, amount_cents: 123,
    }] })));
    const row = screen.getByRole("row", { name: /ALT-000009/ });
    expect(within(row).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "ALT-000009", "Individual 42", "Fan-in", "Low", "49", "$1.23",
    ]);
    expect(within(row).getByRole("link")).toHaveAttribute("href", "/alerts/ALT-000009");
  });
});

describe("fetchers", () => {
  it("send scope params and leave undefined ones out", async () => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    await fetchDashboard({ range: "7d", unit: "msb", country: undefined });
    await searchLedger("  1001 ");
    const urls = fetchMock.mock.calls.map((c) => String((c as unknown[])[0]));
    expect(urls[0]).toMatch(/\/v1\/dashboard\?range=7d&unit=msb$/);
    expect(urls[1]).toMatch(/\/v1\/search\?q=1001$/);
  });
});
