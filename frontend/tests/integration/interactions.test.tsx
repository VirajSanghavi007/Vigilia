import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { useState } from "react";
import App from "../../src/App";
import { AlertsTable } from "../../src/components/AlertsTable";
import { ScopeProvider } from "../../src/components/ScopeContext";
import { getDashboard } from "../../src/data/mock";

// The alerts table with the demo alerts and a search box, as the overview
// had it before the overview moved to the ledger: it comes back there when
// the detector exists (ROADMAP step 6). Exercises the search box -> table
// filter and pager wiring.
function AlertsHarness() {
  const d = getDashboard();
  const [q, setQ] = useState("");
  return (
    <MemoryRouter>
      <ScopeProvider>
        <input aria-label="Search alerts" value={q} onChange={(e) => setQ(e.target.value)} />
        <AlertsTable alerts={d.alerts} highRisk={d.highRiskAlerts} query={q} />
      </ScopeProvider>
    </MemoryRouter>
  );
}

const table = () => screen.getByRole("region", { name: "Recent alerts" });
const bodyRows = () => within(table()).getAllByRole("row").slice(1);

describe("alerts table interactions", () => {
  it("pages forward and back", async () => {
    const user = userEvent.setup();
    render(<AlertsHarness />);
    expect(within(table()).getByText("Showing 1-5 of 10 alerts")).toBeInTheDocument();
    expect(within(table()).getByText("Orion Trading FZE")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(within(table()).getByText("Showing 6-10 of 10 alerts")).toBeInTheDocument();
    expect(within(table()).queryByText("Orion Trading FZE")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "1" }));
    expect(within(table()).getByText("Showing 1-5 of 10 alerts")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
  });

  it("filters from the header search and resets to page 1", async () => {
    const user = userEvent.setup();
    render(<AlertsHarness />);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    // Matches 9 alerts, so a stale page 2 would still be valid: proves the reset.
    await user.type(screen.getByRole("textbox", { name: "Search alerts" }), "ALF-50");
    expect(within(table()).getByText("Showing 1-5 of 9 alerts")).toBeInTheDocument();
  });

  it("narrows the table to matching typology", async () => {
    const user = userEvent.setup();
    render(<AlertsHarness />);
    await user.type(screen.getByRole("textbox", { name: "Search alerts" }), "sanctions");
    expect(bodyRows()).toHaveLength(2);
    expect(within(table()).getByText("Showing 1-2 of 2 alerts")).toBeInTheDocument();
  });

  it("shows an empty state when nothing matches", async () => {
    const user = userEvent.setup();
    render(<AlertsHarness />);
    await user.type(screen.getByRole("textbox", { name: "Search alerts" }), "zzz");
    expect(within(table()).getByText('No alerts match "zzz"')).toBeInTheDocument();
    expect(within(table()).getByText("Showing 0-0 of 0 alerts")).toBeInTheDocument();
  });

  it("highlights the selected sidebar item", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><App /></MemoryRouter>);
    const cases = screen.getByRole("link", { name: /Cases/ });
    await user.click(cases);
    expect(cases).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: /Overview/ })).not.toHaveAttribute("aria-current");
  });
});
